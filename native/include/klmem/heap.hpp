// A thread-safe heap over an mmap'd arena: boundary tags, an explicit free list,
// splitting, immediate coalescing and a choice of first, best or worst fit.
#pragma once
#include <algorithm>
#include <cstdint>
#include <mutex>
#include <stdexcept>
#include <vector>

#include "klmem/os.hpp"

namespace klmem {

enum class Fit { First, Best, Worst };

struct HeapStats {
    std::size_t arena, used, free, largest_free, free_blocks, used_blocks;
    double external_fragmentation() const {
        return free == 0 ? 0.0 : 1.0 - static_cast<double>(largest_free) / static_cast<double>(free);
    }
};

struct BlockInfo {
    std::size_t offset, size;  // payload offset from the start of the arena, and payload bytes
    bool used;
};

class Heap {
public:
    static constexpr std::size_t kAlign = 16;

    Heap(std::size_t bytes, Fit fit) : arena_(bytes, PROT_READ | PROT_WRITE), fit_(fit) {
        Header* head = first();
        head->size = arena_.size() - sizeof(Header);
        head->prev_size = 0;
        head->used = 0;
        push(head);
    }

    void* allocate(std::size_t bytes) {
        if (bytes == 0 || bytes > arena_.size()) return nullptr;
        const std::size_t need = round_up(std::max(bytes, sizeof(Links)), kAlign);
        std::lock_guard<std::mutex> lock(mutex_);
        Header* chosen = find(need);
        if (!chosen) return nullptr;
        unlink(chosen);
        split(chosen, need);
        chosen->used = 1;
        return payload(chosen);
    }

    void release(void* pointer) {
        if (!pointer) return;
        std::lock_guard<std::mutex> lock(mutex_);
        Header* block = checked(pointer);
        block->used = 0;
        if (Header* after = next(block); after && !after->used) {
            unlink(after);
            absorb(block, after);
        }
        if (Header* before = previous(block); before && !before->used) {
            unlink(before);
            absorb(before, block);
            block = before;
        }
        push(block);
    }

    // Hand whole free pages back to the kernel. Returns the number of bytes released.
    std::size_t trim() {
        std::lock_guard<std::mutex> lock(mutex_);
        const std::size_t page = page_size();
        std::size_t released = 0;
        for (Header* block = head_; block; block = links(block)->next) {
            auto start = reinterpret_cast<std::uintptr_t>(payload(block)) + sizeof(Links);
            auto end = reinterpret_cast<std::uintptr_t>(payload(block)) + block->size;
            start = round_up(start, page);
            end = end / page * page;
            if (end > start && madvise(reinterpret_cast<void*>(start), end - start, MADV_DONTNEED) == 0) {
                released += end - start;
            }
        }
        return released;
    }

    std::vector<BlockInfo> blocks() {
        std::lock_guard<std::mutex> lock(mutex_);
        std::vector<BlockInfo> result;
        for (Header* b = first(); b; b = next(b)) {
            result.push_back({static_cast<std::size_t>(payload(b) - arena_.data()), b->size, b->used != 0});
        }
        return result;
    }

    HeapStats stats() {
        HeapStats s{arena_.size(), 0, 0, 0, 0, 0};
        for (const BlockInfo& b : blocks()) {
            if (b.used) {
                s.used += b.size;
                ++s.used_blocks;
            } else {
                s.free += b.size;
                ++s.free_blocks;
                s.largest_free = std::max(s.largest_free, b.size);
            }
        }
        return s;
    }

    // Walks the arena and the free list and throws if either is inconsistent.
    void check() {
        std::lock_guard<std::mutex> lock(mutex_);
        std::size_t covered = 0, free_in_arena = 0, prev = 0;
        bool prev_free = false;
        for (Header* b = first(); b; b = next(b)) {
            if (b->prev_size != prev) throw std::logic_error("broken boundary tag");
            if (b->size % kAlign) throw std::logic_error("misaligned block");
            if (prev_free && !b->used) throw std::logic_error("adjacent free blocks were not coalesced");
            covered += sizeof(Header) + b->size;
            free_in_arena += b->used ? 0 : 1;
            prev = b->size;
            prev_free = !b->used;
        }
        if (covered != arena_.size()) throw std::logic_error("blocks do not cover the arena");
        std::size_t listed = 0;
        for (Header* b = head_; b; b = links(b)->next) {
            if (b->used) throw std::logic_error("used block on the free list");
            if (++listed > free_in_arena) break;
        }
        if (listed != free_in_arena) throw std::logic_error("free list does not match the arena");
    }

private:
    struct alignas(kAlign) Header {
        std::size_t size;       // payload bytes
        std::size_t prev_size;  // payload bytes of the block before this one, 0 for the first
        std::size_t used;
    };
    struct Links {  // lives inside the payload of a free block
        Header* prev;
        Header* next;
    };

    static unsigned char* payload(Header* h) { return reinterpret_cast<unsigned char*>(h) + sizeof(Header); }
    static Links* links(Header* h) { return reinterpret_cast<Links*>(payload(h)); }
    Header* first() { return reinterpret_cast<Header*>(arena_.data()); }

    Header* next(Header* h) {
        unsigned char* after = payload(h) + h->size;
        return after < arena_.data() + arena_.size() ? reinterpret_cast<Header*>(after) : nullptr;
    }
    Header* previous(Header* h) {
        if (h == first()) return nullptr;
        return reinterpret_cast<Header*>(reinterpret_cast<unsigned char*>(h) - h->prev_size - sizeof(Header));
    }

    Header* checked(void* pointer) {
        auto* p = static_cast<unsigned char*>(pointer);
        // Walk the arena so that foreign pointers, interior pointers and double frees are rejected.
        for (Header* b = first(); b; b = next(b)) {
            if (payload(b) == p) {
                if (!b->used) throw std::invalid_argument("double free");
                return b;
            }
        }
        throw std::invalid_argument("pointer is not the start of an allocation");
    }

    Header* find(std::size_t need) {
        Header* chosen = nullptr;
        for (Header* b = head_; b; b = links(b)->next) {
            if (b->size < need) continue;
            bool better = !chosen;
            if (chosen && fit_ == Fit::First) better = b < chosen;  // lowest address
            if (chosen && fit_ == Fit::Best) better = b->size < chosen->size || (b->size == chosen->size && b < chosen);
            if (chosen && fit_ == Fit::Worst) better = b->size > chosen->size || (b->size == chosen->size && b < chosen);
            if (better) chosen = b;
        }
        return chosen;
    }

    void split(Header* block, std::size_t need) {
        if (block->size < need + sizeof(Header) + sizeof(Links)) return;
        auto* rest = reinterpret_cast<Header*>(payload(block) + need);
        rest->size = block->size - need - sizeof(Header);
        rest->prev_size = need;
        rest->used = 0;
        block->size = need;
        if (Header* after = next(rest)) after->prev_size = rest->size;
        push(rest);
    }

    void absorb(Header* into, Header* from) {
        into->size += sizeof(Header) + from->size;
        if (Header* after = next(into)) after->prev_size = into->size;
    }

    void push(Header* h) {
        links(h)->prev = nullptr;
        links(h)->next = head_;
        if (head_) links(head_)->prev = h;
        head_ = h;
    }
    void unlink(Header* h) {
        Links* l = links(h);
        if (l->prev) links(l->prev)->next = l->next;
        else head_ = l->next;
        if (l->next) links(l->next)->prev = l->prev;
    }

    Mapping arena_;
    Fit fit_;
    Header* head_ = nullptr;
    std::mutex mutex_;
};

}  // namespace klmem
