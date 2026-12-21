// Command-line front end. Every command prints one JSON object.
//   klmem pager <fifo|clock> <frames> <pages> <ref,ref,...>   a ref is a page number; suffix w to write
//   klmem heap <first|best|worst> <arena-bytes> <op,op,...>   a<bytes> allocates, f<n> frees the n-th allocation
//   klmem bench <operations>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <sstream>
#include <string>

#include "klmem/buddy.hpp"
#include "klmem/heap.hpp"
#include "klmem/pager.hpp"

namespace {

std::vector<std::string> split(const std::string& text) {
    std::vector<std::string> parts;
    std::stringstream stream(text);
    for (std::string part; std::getline(stream, part, ',');) parts.push_back(part);
    return parts;
}

std::size_t number(const std::string& text) {
    if (text.empty() || text.find_first_not_of("0123456789") != std::string::npos) {
        throw std::invalid_argument("not a number: " + text);
    }
    return std::stoull(text);
}

int run_pager(const std::string& policy, std::size_t frames, std::size_t pages, const std::string& refs) {
    if (policy != "fifo" && policy != "clock") throw std::invalid_argument("policy must be fifo or clock");
    if (pages > 1024 || frames > 1024) throw std::invalid_argument("at most 1024 pages and frames");
    klmem::Pager pager(pages, frames, policy == "fifo" ? klmem::Replacement::Fifo : klmem::Replacement::Clock);
    std::vector<unsigned char> expected(pages, 0);
    bool intact = true;
    std::string trace;
    for (std::string ref : split(refs)) {
        const bool write = !ref.empty() && ref.back() == 'w';
        if (write) ref.pop_back();
        const std::size_t page = number(ref);
        if (page >= pages) throw std::invalid_argument("page out of range: " + ref);
        const std::size_t before = pager.stats().page_faults;
        volatile unsigned char* cell = pager.page(page);
        if (*cell != expected[page]) intact = false;  // did the contents survive eviction and reload?
        if (write) *cell = ++expected[page];
        if (!trace.empty()) trace += ',';
        trace += "{\"page\":" + std::to_string(page) + ",\"write\":" + (write ? "true" : "false") +
                 ",\"fault\":" + (pager.stats().page_faults > before ? "true" : "false") + ",\"frames\":[";
        const std::vector<int>& now = pager.frames();
        for (std::size_t i = 0; i < now.size(); ++i) trace += (i ? "," : "") + std::to_string(now[i]);
        trace += "]}";
    }
    const klmem::PagerStats& s = pager.stats();
    std::printf("{\"page_size\":%zu,\"page_faults\":%zu,\"soft_faults\":%zu,\"evictions\":%zu,\"write_backs\":%zu,"
                "\"data_intact\":%s,\"trace\":[%s]}\n",
                klmem::page_size(), s.page_faults, s.soft_faults, s.evictions, s.write_backs,
                intact ? "true" : "false", trace.c_str());
    return 0;
}

int run_heap(const std::string& policy, std::size_t bytes, const std::string& ops) {
    if (policy != "first" && policy != "best" && policy != "worst") throw std::invalid_argument("unknown fit");
    if (bytes < 64 || bytes > (64u << 20)) throw std::invalid_argument("arena must be 64 bytes to 64 MiB");
    const klmem::Fit fit = policy == "first" ? klmem::Fit::First : policy == "best" ? klmem::Fit::Best : klmem::Fit::Worst;
    klmem::Heap heap(bytes, fit);
    std::vector<void*> pointers;
    std::size_t failed = 0;
    for (const std::string& op : split(ops)) {
        if (op.size() < 2 || (op[0] != 'a' && op[0] != 'f')) throw std::invalid_argument("bad operation: " + op);
        const std::size_t value = number(op.substr(1));
        if (op[0] == 'a') {
            void* p = heap.allocate(value);
            if (p) std::memset(p, 0xAB, value);  // the memory is real: use it
            else ++failed;
            pointers.push_back(p);
        } else {
            if (value >= pointers.size()) throw std::invalid_argument("no such allocation: " + op);
            heap.release(pointers[value]);
            pointers[value] = nullptr;
        }
        heap.check();
    }
    const klmem::HeapStats s = heap.stats();
    std::string blocks;
    for (const klmem::BlockInfo& b : heap.blocks()) {
        if (!blocks.empty()) blocks += ',';
        blocks += "{\"offset\":" + std::to_string(b.offset) + ",\"size\":" + std::to_string(b.size) +
                  ",\"used\":" + (b.used ? "true" : "false") + "}";
    }
    std::printf("{\"arena\":%zu,\"used\":%zu,\"free\":%zu,\"largest_free\":%zu,\"failed\":%zu,"
                "\"external_fragmentation\":%.6f,\"blocks\":[%s]}\n",
                s.arena, s.used, s.free, s.largest_free, failed, s.external_fragmentation(), blocks.c_str());
    return 0;
}

template <class Alloc, class Free>
double churn(std::size_t operations, Alloc allocate, Free release) {
    std::mt19937 random(42);
    std::vector<void*> live(512, nullptr);
    const auto start = std::chrono::steady_clock::now();
    for (std::size_t i = 0; i < operations; ++i) {
        void*& slot = live[random() % live.size()];
        if (slot) {
            release(slot);
            slot = nullptr;
        } else {
            slot = allocate(16 + random() % 2048);
            if (slot) *static_cast<volatile char*>(slot) = 1;
        }
    }
    const std::chrono::duration<double> seconds = std::chrono::steady_clock::now() - start;
    for (void* p : live) {
        if (p) release(p);
    }
    return static_cast<double>(operations) / seconds.count();
}

int run_bench(std::size_t operations) {
    const char* names[] = {"first", "best", "worst"};
    const klmem::Fit fits[] = {klmem::Fit::First, klmem::Fit::Best, klmem::Fit::Worst};
    std::printf("{\"operations\":%zu", operations);
    for (int i = 0; i < 3; ++i) {
        klmem::Heap heap(8u << 20, fits[i]);
        std::printf(",\"heap_%s_ops_per_s\":%.0f", names[i],
                    churn(operations, [&](std::size_t n) { return heap.allocate(n); },
                          [&](void* p) { heap.release(p); }));
    }
    klmem::Buddy buddy(8u << 20);
    std::printf(",\"buddy_ops_per_s\":%.0f", churn(operations, [&](std::size_t n) { return buddy.allocate(n); },
                                                   [&](void* p) { buddy.release(p); }));
    std::printf(",\"glibc_malloc_ops_per_s\":%.0f}\n",
                churn(operations, [](std::size_t n) { return std::malloc(n); }, [](void* p) { std::free(p); }));
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    try {
        const std::string command = argc > 1 ? argv[1] : "";
        if (command == "pager" && argc == 6) return run_pager(argv[2], number(argv[3]), number(argv[4]), argv[5]);
        if (command == "heap" && argc == 5) return run_heap(argv[2], number(argv[3]), argv[4]);
        if (command == "bench" && argc == 3) return run_bench(number(argv[2]));
        std::fprintf(stderr, "usage: klmem pager|heap|bench ...\n");
        return 2;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "%s\n", error.what());
        return 2;
    }
}
