// winproc: snapshot of the real processes on a Windows machine, as KernelLab import JSON.
// CPU use and page-fault rate are measured between consecutive samples.
// --record N keeps sampling for N seconds, to show which processes keep growing.
// Only names and resource counters are read: no command lines, paths or process memory.
#ifndef _WIN32
#error "winproc builds for Windows only"
#endif
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#include <windows.h>
#include <psapi.h>
#include <tlhelp32.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace {

struct Sample {
    std::string name;
    DWORD threads = 0;
    bool accessible = false;  // false for protected system processes
    unsigned long long created = 0, cpu = 0;  // 100 ns units
    unsigned long long working_set = 0, private_bytes = 0, faults = 0;
};

// Closes the handle on every path.
struct Handle {
    HANDLE h;
    explicit Handle(HANDLE handle) : h(handle) {}
    ~Handle() { if (h && h != INVALID_HANDLE_VALUE) CloseHandle(h); }
    Handle(const Handle&) = delete;
    Handle& operator=(const Handle&) = delete;
};

unsigned long long ticks(const FILETIME& t) {
    return (static_cast<unsigned long long>(t.dwHighDateTime) << 32) | t.dwLowDateTime;
}

std::string utf8(const wchar_t* text) {
    const int size = WideCharToMultiByte(CP_UTF8, 0, text, -1, nullptr, 0, nullptr, nullptr);
    if (size <= 1) return "";
    std::string out(static_cast<size_t>(size), '\0');
    WideCharToMultiByte(CP_UTF8, 0, text, -1, &out[0], size, nullptr, nullptr);
    out.resize(static_cast<size_t>(size - 1));
    return out;
}

std::string json_string(const std::string& text) {
    std::string out = "\"";
    for (unsigned char c : text) {
        if (c == '"' || c == '\\') {
            out += '\\';
            out += static_cast<char>(c);
        } else if (c < 0x20) {
            char escaped[8];
            std::snprintf(escaped, sizeof escaped, "\\u%04x", c);
            out += escaped;
        } else {
            out += static_cast<char>(c);
        }
    }
    return out + "\"";
}

std::map<DWORD, Sample> sample() {
    std::map<DWORD, Sample> result;
    Handle list(CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0));
    if (list.h == INVALID_HANDLE_VALUE) return result;
    PROCESSENTRY32W entry;
    entry.dwSize = sizeof entry;
    for (BOOL more = Process32FirstW(list.h, &entry); more; more = Process32NextW(list.h, &entry)) {
        if (entry.th32ProcessID == 0) continue;  // the idle "process"
        Sample s;
        s.name = utf8(entry.szExeFile);
        s.threads = entry.cntThreads;
        Handle process(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, entry.th32ProcessID));
        if (process.h) {
            FILETIME created, exited, kernel, user;
            PROCESS_MEMORY_COUNTERS_EX memory;
            if (GetProcessTimes(process.h, &created, &exited, &kernel, &user) &&
                GetProcessMemoryInfo(process.h, reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&memory), sizeof memory)) {
                s.accessible = true;
                s.created = ticks(created);
                s.cpu = ticks(kernel) + ticks(user);
                s.working_set = memory.WorkingSetSize;
                s.private_bytes = memory.PrivateUsage;
                s.faults = memory.PageFaultCount;
            }
        }
        result[entry.th32ProcessID] = std::move(s);
    }
    return result;
}

// Writes one snapshot object, comparing `after` with `before` taken `seconds` earlier.
void write_snapshot(std::FILE* out, const std::map<DWORD, Sample>& before,
                    const std::map<DWORD, Sample>& after, double seconds) {
    SYSTEM_INFO system;
    GetSystemInfo(&system);
    MEMORYSTATUSEX memory;
    memory.dwLength = sizeof memory;
    GlobalMemoryStatusEx(&memory);
    SYSTEMTIME now;
    GetSystemTime(&now);

    std::fprintf(out, "{\"taken_at\":\"%04d-%02d-%02dT%02d:%02d:%02d+00:00\",\"source\":\"winproc (C++)\",",
                 now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute, now.wSecond);
    std::fprintf(out, "\"cpus\":%lu,\"memory_total_bytes\":%llu,\"memory_available_bytes\":%llu,\"processes\":[",
                 system.dwNumberOfProcessors, memory.ullTotalPhys, memory.ullAvailPhys);
    bool first = true;
    for (const auto& item : after) {
        const Sample& s = item.second;
        double cpu_percent = 0, fault_rate = 0;
        const auto old = before.find(item.first);
        // The creation time guards against a PID being reused between the two samples.
        if (s.accessible && old != before.end() && old->second.accessible && old->second.created == s.created) {
            cpu_percent = static_cast<double>(s.cpu - old->second.cpu) / 1e7 / seconds /
                          system.dwNumberOfProcessors * 100.0;
            if (s.faults >= old->second.faults) fault_rate = static_cast<double>(s.faults - old->second.faults) / seconds;
        }
        std::fprintf(out,
                     "%s\n{\"pid\":\"%lu\",\"name\":%s,\"started\":\"%llu\",\"threads\":%lu,\"accessible\":%s,\"cpu_seconds\":%.3f,"
                     "\"cpu_percent\":%.2f,\"rss_bytes\":%llu,\"private_bytes\":%llu,\"page_faults\":%llu,"
                     "\"page_faults_per_sec\":%.1f}",
                     first ? "" : ",", item.first, json_string(s.name).c_str(), s.created, s.threads,
                     s.accessible ? "true" : "false", static_cast<double>(s.cpu) / 1e7, cpu_percent,
                     s.working_set, s.private_bytes, s.faults, fault_rate);
        first = false;
    }
    std::fprintf(out, "\n]}");
}

}  // namespace

int main(int argc, char** argv) {
    int interval = 500, record = 0, every = 5;
    const char* path = nullptr;
    bool usage = false;
    for (int i = 1; i < argc; ++i) {
        const bool value = i + 1 < argc;
        if (!std::strcmp(argv[i], "--interval") && value) interval = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "--record") && value) record = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "--every") && value) every = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "--out") && value) path = argv[++i];
        else usage = true;
    }
    // At most 120 intervals keeps a recording small enough to open in a browser.
    if (usage || interval < 50 || interval > 10000 || record < 0 || every < 1 || every > 3600 || record / every > 120) {
        std::fprintf(stderr, "usage: winproc [--interval ms] [--record seconds [--every seconds]] [--out file.json]\n"
                             "       record divided by every may be at most 120\n");
        return 2;
    }

    std::FILE* out = path ? std::fopen(path, "wb") : stdout;
    if (!out) {
        std::fprintf(stderr, "cannot write %s\n", path);
        return 1;
    }
    auto before = sample();
    ULONGLONG previous = GetTickCount64();
    const int count = record ? record / every + 1 : 1;
    if (record) std::fprintf(out, "{\"source\":\"winproc (C++)\",\"snapshots\":[\n");
    for (int i = 0; i < count; ++i) {
        Sleep(static_cast<DWORD>(i == 0 ? interval : every * 1000));
        auto after = sample();
        const ULONGLONG now = GetTickCount64();
        if (after.empty()) {
            std::fprintf(stderr, "could not list processes (error %lu)\n", GetLastError());
            return 1;
        }
        if (i) std::fprintf(out, ",\n");
        write_snapshot(out, before, after, static_cast<double>(now - previous) / 1000.0);
        if (record) std::fprintf(stderr, "sample %d of %d\n", i + 1, count);
        before = std::move(after);
        previous = now;
    }
    std::fprintf(out, record ? "\n]}\n" : "\n");
    if (path) std::fclose(out);
    return 0;
}
