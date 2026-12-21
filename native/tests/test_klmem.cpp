#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <thread>

#include "klmem/buddy.hpp"
#include "klmem/heap.hpp"
#include "klmem/pager.hpp"

#define CHECK(condition)                                                                \
    do {                                                                                \
        if (!(condition)) {                                                             \
            std::fprintf(stderr, "FAILED %s:%d: %s\n", __FILE__, __LINE__, #condition); \
            std::exit(1);                                                               \
        }                                                                               \
    } while (0)

template <class F>
bool throws(F f) {
    try {
        f();
    } catch (const std::exception&) {
        return true;
    }
    return false;
}

static void heap_basics() {
    klmem::Heap heap(1 << 16, klmem::Fit::First);
    void* a = heap.allocate(100);
    void* b = heap.allocate(200);
    void* c = heap.allocate(300);
    CHECK(a && b && c);
    CHECK(reinterpret_cast<std::uintptr_t>(a) % klmem::Heap::kAlign == 0);
    heap.release(a);
    heap.release(c);
    heap.release(b);  // merges with both neighbours
    heap.check();
    CHECK(heap.stats().free_blocks == 1);
    CHECK(throws([&] { heap.release(a); }));  // double free
    int local = 0;
    CHECK(throws([&] { heap.release(&local); }));
    CHECK(heap.allocate(1 << 20) == nullptr);
}

static void fit_policies_choose_differently() {
    for (klmem::Fit fit : {klmem::Fit::First, klmem::Fit::Best, klmem::Fit::Worst}) {
        klmem::Heap heap(1 << 16, fit);
        void* big = heap.allocate(4096);
        void* keep1 = heap.allocate(64);
        void* small = heap.allocate(512);
        void* keep2 = heap.allocate(64);
        CHECK(keep1 && keep2);
        heap.release(big);
        heap.release(small);
        void* chosen = heap.allocate(256);
        if (fit == klmem::Fit::First) CHECK(chosen == big);
        if (fit == klmem::Fit::Best) CHECK(chosen == small);
        if (fit == klmem::Fit::Worst) CHECK(chosen > keep2);  // the untouched tail is largest
    }
}

// Random allocate/free from several threads; every block is filled and re-read to catch overlap.
static void heap_survives_concurrent_churn() {
    klmem::Heap heap(8 << 20, klmem::Fit::Best);
    auto worker = [&heap](unsigned seed) {
        std::mt19937 random(seed);
        struct Live {
            unsigned char* p = nullptr;
            std::size_t n = 0;
            unsigned char tag = 0;
        };
        std::vector<Live> live(64);
        for (int i = 0; i < 3000; ++i) {
            Live& slot = live[random() % live.size()];
            if (slot.p) {
                for (std::size_t k = 0; k < slot.n; ++k) CHECK(slot.p[k] == slot.tag);
                heap.release(slot.p);
                slot = {};
            } else {
                slot.n = 1 + random() % 2000;
                slot.tag = static_cast<unsigned char>(random());
                slot.p = static_cast<unsigned char*>(heap.allocate(slot.n));
                CHECK(slot.p);
                std::memset(slot.p, slot.tag, slot.n);
            }
        }
        for (Live& slot : live) heap.release(slot.p);
    };
    std::vector<std::thread> threads;
    for (unsigned t = 0; t < 4; ++t) threads.emplace_back(worker, t + 1);
    for (auto& t : threads) t.join();
    heap.check();
    CHECK(heap.stats().used == 0 && heap.stats().free_blocks == 1);
    CHECK(heap.trim() > 0);
}

static void buddy_splits_and_merges() {
    klmem::Buddy buddy(1 << 12);
    void* a = buddy.allocate(100);
    void* b = buddy.allocate(100);
    CHECK(static_cast<char*>(b) - static_cast<char*>(a) == 128);
    CHECK(buddy.largest_free() == 2048);
    buddy.release(a);
    buddy.release(b);
    CHECK(buddy.largest_free() == 4096);
    CHECK(throws([&] { buddy.release(a); }));
    CHECK(throws([] { klmem::Buddy bad(1000); }));
}

static void pager_keeps_data_across_eviction() {
    for (klmem::Replacement policy : {klmem::Replacement::Fifo, klmem::Replacement::Clock}) {
        klmem::Pager pager(32, 4, policy);
        const std::size_t size = klmem::page_size();
        for (std::size_t p = 0; p < 32; ++p) std::memset(pager.page(p), static_cast<int>(p + 1), size);
        for (std::size_t p = 0; p < 32; ++p) {
            const volatile unsigned char* page = pager.page(p);
            CHECK(page[0] == p + 1 && page[size - 1] == p + 1);
        }
        CHECK(pager.stats().page_faults == 64);
        CHECK(pager.stats().write_backs == 32);  // only written pages are copied to swap
        std::size_t resident = 0;
        for (std::size_t p = 0; p < 32; ++p) resident += pager.resident(p);
        CHECK(resident == 4);
    }
}

int main() {
    heap_basics();
    fit_policies_choose_differently();
    heap_survives_concurrent_churn();
    buddy_splits_and_merges();
    pager_keeps_data_across_eviction();
    std::puts("all native tests passed");
}
