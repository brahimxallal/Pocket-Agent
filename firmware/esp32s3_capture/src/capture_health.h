#pragma once
#include <stdint.h>

// Timestamp/publication evidence only. No USB actions or image-content heuristics.
namespace capture {
inline int64_t age_us(int64_t now,int64_t then) { return now>then ? now-then : 0; }
struct Sample {
    int64_t now_us=0, opened_at=0, published_at=0;
    bool open=false, reconfiguring=false, gone_seen=false;
    unsigned callbacks_since_publication=0;
};
struct Health {
    const char *state="no_device", *cause="disconnected";
    bool fresh=false;
    int64_t frame_age_ms=-1, open_age_ms=-1;
};
struct Supervisor {
    uint64_t self_recoveries=0;
    bool was_stalled=false;
    Health tick(const Sample &s) {
        Health h;
        if(!s.open || s.gone_seen) { was_stalled=false; return h; }
        h.open_age_ms=age_us(s.now_us,s.opened_at)/1000;
        if(s.published_at) h.frame_age_ms=age_us(s.now_us,s.published_at)/1000;
        if(s.reconfiguring) {
            h.state="reconfiguring"; h.cause="none"; was_stalled=false; return h;
        }
        const int64_t age=age_us(s.now_us,s.published_at ? s.published_at : s.opened_at);
        if(s.published_at && age<=500000) {
            h.state="fresh"; h.cause="none"; h.fresh=true;
            if(was_stalled) ++self_recoveries;
            was_stalled=false;
        } else if(age<5000000) {
            h.state=s.published_at ? "late" : "waiting_first"; h.cause="none";
        } else {
            h.state=age<30000000 ? "stalled" : "power_cycle_required";
            h.cause=s.callbacks_since_publication ? "invalid_frames" :
                (s.published_at ? "no_callbacks" : "no_first_frame");
            was_stalled=true;
        }
        return h;
    }
};
}
