// Binary buddy allocator over an mmap'd arena: power-of-two blocks that split on
// allocation and merge with their buddy on release.
#pragma once
#include <algorithm>
#include <mutex>
#include <set>
#include <stdexcept>
#include <vector>

#include "klmem/os.hpp"

namespace klmem {

class Buddy {
public:
    static constexpr std::size_t kMinBlock = 32;

    explicit Buddy(std::size_t bytes) : arena_(checked_size(bytes), PROT_READ | PROT_WRITE), size_(bytes) {
        while ((kMinBlock << top_) < size_) ++top_;
        free_.resize(top_ + 1);
        free_[top_].insert(0);
        allocated_.assign(size_ / kMinBlock, -1);
    }

    void* allocate(std::size_t bytes) {
        if (bytes == 0 || bytes > size_) return nullptr;
        int order = 0;
        while ((kMinBlock << order) < bytes) ++order;
        std::lock_guard<std::mutex> lock(mutex_);
        int from = order;
        while (from <= top_ && free_[from].empty()) ++from;
        if (from > top_) return nullptr;
        const std::size_t offset = *free_[from].begin();
        free_[from].erase(free_[from].begin());
        while (from > order) {  // split, keeping the lower half
            --from;
            free_[from].insert(offset + (kMinBlock << from));
        }
        allocated_[offset / kMinBlock] = order;
        return arena_.data() + offset;
    }

    void release(void* pointer) {
        if (!pointer) return;
        std::lock_guard<std::mutex> lock(mutex_);
        auto* p = static_cast<unsigned char*>(pointer);
        if (p < arena_.data() || p >= arena_.data() + size_ || (p - arena_.data()) % kMinBlock) {
            throw std::invalid_argument("pointer does not belong to this allocator");
        }
        std::size_t offset = static_cast<std::size_t>(p - arena_.data());
        int order = allocated_[offset / kMinBlock];
        if (order < 0) throw std::invalid_argument("double free or interior pointer");
        allocated_[offset / kMinBlock] = -1;
        while (order < top_) {
            auto buddy = free_[order].find(offset ^ (kMinBlock << order));
            if (buddy == free_[order].end()) break;
            offset = std::min(offset, *buddy);
            free_[order].erase(buddy);
            ++order;
        }
        free_[order].insert(offset);
    }

    std::size_t largest_free() {
        std::lock_guard<std::mutex> lock(mutex_);
        for (int order = top_; order >= 0; --order) {
            if (!free_[order].empty()) return kMinBlock << order;
        }
        return 0;
    }

private:
    static std::size_t checked_size(std::size_t bytes) {
        if (bytes < kMinBlock || (bytes & (bytes - 1))) throw std::invalid_argument("size must be a power of two");
        return bytes;
    }

    Mapping arena_;
    std::size_t size_;
    int top_ = 0;
    std::vector<std::set<std::size_t>> free_;  // free block offsets, one set per order
    std::vector<int> allocated_;               // order of the allocation starting at each slot, or -1
    std::mutex mutex_;
};

}  // namespace klmem
