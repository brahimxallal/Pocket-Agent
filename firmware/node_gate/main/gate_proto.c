#include "gate_proto.h"
#include <string.h>
#include "cJSON.h"
#include "mbedtls/sha256.h"

static const char *STATES[] = {"idle", "listening", "thinking", "acting", "asking", "paused", "done", "error"};
static const char *WORDS[] = {"IDLE", "LISTENING", "THINKING", "ACTING", "ASKING", "PAUSED", "DONE", "ERROR"};
static const char *ENDS[] = {"approved", "declined", "void", "timeout"};
static const char *END_WORDS[] = {"APPROVED", "DECLINED", "VOID", "TIMED OUT"};

const char *gate_state_word(gate_state_t s) {
    return (unsigned)s < sizeof WORDS / sizeof *WORDS ? WORDS[s] : "?";
}

const char *gate_end_word(gate_end_t r) {
    return (unsigned)r < sizeof END_WORDS / sizeof *END_WORDS ? END_WORDS[r] : "?";
}

static int lookup(const char *s, const char *const *table, int n) {
    for (int i = 0; i < n; i++) if (!strcmp(s, table[i])) return i;
    return -1;
}

// Copy at most max characters, one '?' per non-ASCII UTF-8 sequence or control character.
static void copy_clean(char *dst, const char *src, int max) {
    int n = 0;
    for (const unsigned char *p = (const unsigned char *)src; *p && n < max; p++) {
        if (*p >= 0x80) {
            if ((*p & 0xC0) == 0x80) continue;  // continuation byte: already marked
            dst[n++] = '?';
        } else if (*p < 0x20 || *p == 0x7F) {
            dst[n++] = ' ';                     // tabs and newlines read as spaces
        } else {
            dst[n++] = (char)*p;
        }
    }
    dst[n] = 0;
}

static const char *str(const cJSON *obj, const char *name) {
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(obj, name);
    return cJSON_IsString(v) && v->valuestring ? v->valuestring : NULL;
}

bool gate_id_valid(const char *id) {
    if (!id || strlen(id) != GATE_ID_LEN) return false;
    for (const char *p = id; *p; p++)
        if (!((*p >= '0' && *p <= '9') || (*p >= 'a' && *p <= 'f') || (*p >= 'A' && *p <= 'F'))) return false;
    return true;
}

static bool code_valid(const char *c) {
    if (!c || strlen(c) != GATE_CODE_LEN) return false;
    for (const char *p = c; *p; p++)
        if (!((*p >= '0' && *p <= '9') || (*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z'))) return false;
    return true;
}

// The MAC covers this digest, so an answer only counts for the exact text the node was sent.
static void ask_digest(const char *code, const char *line, const char *why, char out[GATE_DIGEST_LEN + 1]) {
    mbedtls_sha256_context c;
    uint8_t h[32];
    mbedtls_sha256_init(&c);
    mbedtls_sha256_starts(&c, 0);
    mbedtls_sha256_update(&c, (const uint8_t *)code, strlen(code));
    mbedtls_sha256_update(&c, (const uint8_t *)"\n", 1);
    mbedtls_sha256_update(&c, (const uint8_t *)line, strlen(line));
    mbedtls_sha256_update(&c, (const uint8_t *)"\n", 1);
    mbedtls_sha256_update(&c, (const uint8_t *)why, strlen(why));
    mbedtls_sha256_finish(&c, h);
    mbedtls_sha256_free(&c);
    static const char hex[] = "0123456789abcdef";
    for (int i = 0; i < GATE_DIGEST_LEN / 2; i++) {
        out[i * 2] = hex[h[i] >> 4];
        out[i * 2 + 1] = hex[h[i] & 15];
    }
    out[GATE_DIGEST_LEN] = 0;
}

// cJSON recurses per nesting level: refuse deep frames before parsing, so a
// "[[[[..." frame can't run the websocket task out of stack.
static bool shallow(const char *json, int len) {
    int depth = 0;
    bool in_str = false, esc = false;
    for (int i = 0; i < len; i++) {
        char ch = json[i];
        if (in_str) {
            if (esc) esc = false;
            else if (ch == '\\') esc = true;
            else if (ch == '"') in_str = false;
        } else if (ch == '"') {
            in_str = true;
        } else if (ch == '{' || ch == '[') {
            if (++depth > GATE_JSON_DEPTH_MAX) return false;
        } else if (ch == '}' || ch == ']') {
            depth--;
        }
    }
    return true;
}

int gate_proto_parse(const char *json, int len, uint32_t epoch, gate_msg_sink_t sink) {
    if (len <= 0 || len > GATE_FRAME_MAX || !shallow(json, len)) return 0;
    cJSON *root = cJSON_ParseWithLength(json, (size_t)len);
    if (!cJSON_IsObject(root)) { cJSON_Delete(root); return 0; }
    int count = 0;
    gate_msg_t m;

    const char *state = str(root, "state");
    if (state) {
        int s = lookup(state, STATES, sizeof STATES / sizeof *STATES);
        if (s >= 0) {
            memset(&m, 0, sizeof m);
            m.kind = MSG_STATE; m.epoch = epoch; m.st.state = (gate_state_t)s;
            const char *d = str(root, "detail");
            copy_clean(m.st.detail, d ? d : "", GATE_DETAIL_MAX);
            sink(&m); count++;
        }
    }

    const char *say = str(root, "say");
    if (say) {
        memset(&m, 0, sizeof m);
        m.kind = MSG_SAY; m.epoch = epoch;
        copy_clean(m.say, say, GATE_SAY_MAX);
        sink(&m); count++;
    }

    const cJSON *ask = cJSON_GetObjectItemCaseSensitive(root, "ask");
    if (cJSON_IsObject(ask)) {
        const char *id = str(ask, "id"), *code = str(ask, "code"), *line = str(ask, "line"), *why = str(ask, "why");
        const cJSON *t = cJSON_GetObjectItemCaseSensitive(ask, "timeout_s");
        if (gate_id_valid(id) && code_valid(code) && line) {   // a malformed ask is ignored: no answer goes back
            memset(&m, 0, sizeof m);
            m.kind = MSG_ASK; m.epoch = epoch;
            memcpy(m.ask.id, id, GATE_ID_LEN);
            for (int i = 0; i < GATE_CODE_LEN; i++)            // shown in capitals, the way the host prints it
                m.ask.code[i] = (code[i] >= 'a' && code[i] <= 'z') ? (char)(code[i] - 32) : code[i];
            copy_clean(m.ask.line, line, GATE_LINE_MAX);
            copy_clean(m.ask.why, why ? why : "", GATE_WHY_MAX);
            ask_digest(code, line, why ? why : "", m.ask.digest);
            double secs = cJSON_IsNumber(t) ? t->valuedouble : 30;
            if (!(secs >= 5)) secs = 5;         // also catches NaN
            if (secs > 120) secs = 120;
            m.ask.timeout_s = (uint16_t)secs;
            sink(&m); count++;
        }
    }

    const cJSON *end = cJSON_GetObjectItemCaseSensitive(root, "ask_end");
    if (cJSON_IsObject(end)) {
        const char *id = str(end, "id"), *res = str(end, "result");
        int r = res ? lookup(res, ENDS, sizeof ENDS / sizeof *ENDS) : -1;
        if (gate_id_valid(id) && r >= 0) {
            memset(&m, 0, sizeof m);
            m.kind = MSG_ASK_END; m.epoch = epoch;
            memcpy(m.end.id, id, GATE_ID_LEN);
            m.end.result = (gate_end_t)r;
            sink(&m); count++;
        }
    }
    cJSON_Delete(root);
    return count;
}
