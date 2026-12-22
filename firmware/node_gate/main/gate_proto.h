// Host frames, parsed and bounded before they reach the UI. Every string is cut to its limit
// and anything outside printable ASCII becomes '?', so the screen never sees raw bytes.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define GATE_FRAME_MAX 1024     // longest text frame accepted from the host
#define GATE_DETAIL_MAX 63
#define GATE_SAY_MAX 120
#define GATE_LINE_MAX 63
#define GATE_WHY_MAX 63
#define GATE_ID_LEN 16
#define GATE_CODE_LEN 4
#define GATE_DIGEST_LEN 16      // hex of SHA-256(code "\n" line "\n" why), over the text as received
#define GATE_JSON_DEPTH_MAX 8   // deeper frames are refused before cJSON sees them

typedef enum {
    GATE_ST_IDLE, GATE_ST_LISTENING, GATE_ST_THINKING, GATE_ST_ACTING,
    GATE_ST_ASKING, GATE_ST_PAUSED, GATE_ST_DONE, GATE_ST_ERROR,
} gate_state_t;

typedef enum { GATE_END_APPROVED, GATE_END_DECLINED, GATE_END_VOID, GATE_END_TIMEOUT } gate_end_t;

typedef enum {
    MSG_STATE, MSG_SAY, MSG_ASK, MSG_ASK_END,   // from the host
    MSG_LINK_UP, MSG_LINK_DOWN,                 // from the network code
} gate_msg_kind_t;

typedef struct {
    gate_msg_kind_t kind;
    uint32_t epoch;             // link generation the message arrived on
    union {
        struct { gate_state_t state; char detail[GATE_DETAIL_MAX + 1]; } st;
        char say[GATE_SAY_MAX + 1];
        struct {
            char id[GATE_ID_LEN + 1];
            char code[GATE_CODE_LEN + 1];
            char line[GATE_LINE_MAX + 1];
            char why[GATE_WHY_MAX + 1];
            char digest[GATE_DIGEST_LEN + 1];
            uint16_t timeout_s;
        } ask;
        struct { char id[GATE_ID_LEN + 1]; gate_end_t result; } end;
    };
} gate_msg_t;

typedef void (*gate_msg_sink_t)(const gate_msg_t *m);

// Parse one text frame. A frame may carry several keys; each valid one goes to sink.
// Returns the number of messages produced.
int gate_proto_parse(const char *json, int len, uint32_t epoch, gate_msg_sink_t sink);
const char *gate_state_word(gate_state_t s);
const char *gate_end_word(gate_end_t r);
bool gate_id_valid(const char *id);
