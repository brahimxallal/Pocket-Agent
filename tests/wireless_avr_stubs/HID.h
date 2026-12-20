#pragma once
#include <vector>
#include <deque>
#include <stdint.h>
struct HIDSubDescriptor {
    const uint8_t *data; unsigned size;
    HIDSubDescriptor(const uint8_t *p,unsigned n):data(p),size(n) {}
};
struct FakeHID {
    unsigned descriptors=0, failures=0;
    std::vector<std::vector<uint8_t>> reports;
    std::vector<uint8_t> descriptor_bytes;
    std::deque<int> returns[8];
    void AppendDescriptor(HIDSubDescriptor *d) {
        ++descriptors; descriptor_bytes.insert(descriptor_bytes.end(),d->data,d->data+d->size);
    }
    int SendReport(uint8_t id,const void *data,int len) {
        std::vector<uint8_t> r(1,id);
        const uint8_t *p=(const uint8_t*)data;
        r.insert(r.end(),p,p+len); reports.push_back(r);
        if(failures) { --failures; return -1; }
        if(id<8 && !returns[id].empty()) {
            const int result=returns[id].front(); returns[id].pop_front(); return result;
        }
        return len+1;
    }
};
inline FakeHID &HID() { static FakeHID h; return h; }
