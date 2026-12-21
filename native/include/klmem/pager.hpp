// Demand paging in user space, driven by real page faults.
//
// A region of virtual pages starts with no access at all. Touching a page raises SIGSEGV; the handler
// picks a victim if every frame is taken, writes it to swap if it is dirty, returns its physical memory
// to the kernel and brings the requested page in. Pages are mapped read-only first so that the first
// write faults too, which is how dirty pages are found.
//
// FIFO and Clock only. True LRU needs to see every access, which page protection cannot do without a
// fault on each one. Single-threaded: one Pager may be active at a time.
#pragma once
#include <csignal>
#include <cstring>
#include <stdexcept>
#include <vector>

#include "klmem/os.hpp"

namespace klmem {

enum class Replacement { Fifo, Clock };

struct PagerStats {
    std::size_t page_faults = 0;  // page was not resident
    std::size_t soft_faults = 0;  // Clock only: resident, faulted to record a reference
    std::size_t evictions = 0;
    std::size_t write_backs = 0;  // dirty pages copied to swap
};

class Pager {
public:
    Pager(std::size_t pages, std::size_t frames, Replacement policy)
        : page_(page_size()), memory_(pages * page_, PROT_NONE), swap_(pages * page_, PROT_READ | PROT_WRITE),
          state_(pages), frames_(frames, -1), policy_(policy) {
        if (pages == 0 || frames == 0) throw std::invalid_argument("pages and frames must be positive");
        if (active_) throw std::logic_error("only one pager can be active");
        struct sigaction action {};
        action.sa_sigaction = &Pager::on_fault;
        action.sa_flags = SA_SIGINFO;
        sigemptyset(&action.sa_mask);
        if (sigaction(SIGSEGV, &action, &previous_) != 0) {
            throw std::system_error(errno, std::generic_category(), "sigaction");
        }
        active_ = this;
    }
    ~Pager() {
        sigaction(SIGSEGV, &previous_, nullptr);
        active_ = nullptr;
    }
    Pager(const Pager&) = delete;
    Pager& operator=(const Pager&) = delete;

    // Plain loads and stores through this pointer cause the faults that drive the pager.
    unsigned char* page(std::size_t index) const { return memory_.data() + index * page_; }
    const PagerStats& stats() const { return stats_; }
    const std::vector<int>& frames() const { return frames_; }
    bool resident(std::size_t index) const { return state_[index].resident; }

private:
    struct State {
        bool resident = false;
        bool referenced = false;
        bool dirty = false;
    };

    static void on_fault(int, siginfo_t* info, void*) {
        auto* address = static_cast<unsigned char*>(info->si_addr);
        Pager* self = active_;
        if (!self || address < self->memory_.data() || address >= self->memory_.data() + self->memory_.size()) {
            signal(SIGSEGV, SIG_DFL);  // a genuine crash: let it happen
            return;
        }
        self->handle(static_cast<std::size_t>(address - self->memory_.data()) / self->page_);
    }

    void protect(std::size_t index, int protection) {
        if (mprotect(page(index), page_, protection) != 0) _exit(70);  // nothing safe to do in a signal handler
    }

    void handle(std::size_t index) {
        State& s = state_[index];
        if (!s.resident) {
            load(index);
        } else if (policy_ == Replacement::Clock && !s.referenced) {
            ++stats_.soft_faults;
            s.referenced = true;
            protect(index, s.dirty ? PROT_READ | PROT_WRITE : PROT_READ);
        } else {
            s.dirty = true;  // resident and readable, so this was a write
            protect(index, PROT_READ | PROT_WRITE);
        }
    }

    void load(std::size_t index) {
        ++stats_.page_faults;
        const std::size_t frame = used_ < frames_.size() ? used_++ : evict();
        protect(index, PROT_READ | PROT_WRITE);
        std::memcpy(page(index), swap_.data() + index * page_, page_);
        protect(index, PROT_READ);
        state_[index] = {true, true, false};
        frames_[frame] = static_cast<int>(index);
    }

    std::size_t evict() {
        if (policy_ == Replacement::Clock) {
            while (state_[frames_[hand_]].referenced) {  // second chance
                state_[frames_[hand_]].referenced = false;
                protect(static_cast<std::size_t>(frames_[hand_]), PROT_NONE);  // contents are kept
                hand_ = (hand_ + 1) % frames_.size();
            }
        }
        const std::size_t frame = hand_;
        hand_ = (hand_ + 1) % frames_.size();
        const auto victim = static_cast<std::size_t>(frames_[frame]);
        if (state_[victim].dirty) {
            protect(victim, PROT_READ);
            std::memcpy(swap_.data() + victim * page_, page(victim), page_);
            ++stats_.write_backs;
        }
        madvise(page(victim), page_, MADV_DONTNEED);  // give the physical page back
        protect(victim, PROT_NONE);
        state_[victim] = {};
        ++stats_.evictions;
        return frame;
    }

    inline static Pager* active_ = nullptr;
    std::size_t page_;
    Mapping memory_, swap_;
    std::vector<State> state_;
    std::vector<int> frames_;
    std::size_t used_ = 0, hand_ = 0;
    Replacement policy_;
    PagerStats stats_;
    struct sigaction previous_ {};
};

}  // namespace klmem
