#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// Caller serializes every method with its protocol mutex/critical section. HID
// execution happens outside that lock. A cached ACK describes the earlier handler
// result, never a fresh HID action or proof of target-application success.
namespace localkvm_protocol {

struct Peer { uint8_t transport; uint32_t address; uint16_t port; };
struct Token { size_t slot; uint32_t revision; };
struct Decision { bool execute; Token token; char status[32]; };

template <size_t Capacity = 32>
class CommandHistory {
    static_assert(Capacity > 0, "History needs bounded storage");
    struct Entry {
        bool used;
        bool pending;
        Peer peer;
        uint16_t sequence;
        uint8_t command;
        uint8_t length;
        uint8_t payload[255];
        char status[32];
        uint32_t revision;
    };
    Entry entries_[Capacity] = {};
    size_t next_slot_ = 0;

    static bool same_peer(const Peer &a, const Peer &b) {
        return a.transport == b.transport && a.address == b.address && a.port == b.port;
    }
    static void copy_status(char (&out)[32], const char *status) {
        if (status == nullptr || strlen(status) >= sizeof(out)) status = "ERR_RESULT";
        strcpy(out, status);
    }
    static Decision reject(const char *status) {
        Decision result = {};
        copy_status(result.status, status);
        return result;
    }

public:
    // Different transports/UDP source endpoints have independent histories. No
    // cross-transport failover deduplication or authenticated ownership is implied.
    // Completed entries can be evicted; an evicted request can execute again.
    // No sequence-order gate: existing controllers can restart with random seeds
    // and reopen UDP with a fresh source port. The wire has no session identity.
    Decision begin(const Peer &peer, uint16_t sequence, uint8_t command,
                   const uint8_t *payload, uint8_t length) {
        if (length && payload == nullptr) return reject("ERR_PAYLOAD");
        for (const Entry &entry : entries_) {
            if (!entry.used || !same_peer(entry.peer, peer) || entry.sequence != sequence) continue;
            if (entry.command != command || entry.length != length ||
                (length && memcmp(entry.payload, payload, length) != 0)) return reject("ERR_SEQ_COLLISION");
            return reject(entry.pending ? "ERR_PENDING" : entry.status);
        }

        size_t slot = Capacity;
        for (size_t offset = 0; offset < Capacity; ++offset) {
            const size_t candidate = (next_slot_ + offset) % Capacity;
            if (!entries_[candidate].used || !entries_[candidate].pending) { slot = candidate; break; }
        }
        if (slot == Capacity) return reject("ERR_HISTORY_FULL");
        Entry &entry = entries_[slot];
        entry.used = true;
        entry.pending = true;
        entry.peer = peer;
        entry.sequence = sequence;
        entry.command = command;
        entry.length = length;
        if (length) memcpy(entry.payload, payload, length);
        ++entry.revision;
        next_slot_ = (slot + 1) % Capacity;
        Decision result = {};
        result.execute = true;
        result.token = Token{slot, entry.revision};
        return result;
    }

    bool finish(const Token &token, const char *status) {
        if (token.slot >= Capacity) return false;
        Entry &entry = entries_[token.slot];
        if (!entry.used || !entry.pending || entry.revision != token.revision) return false;
        copy_status(entry.status, status);
        entry.pending = false;
        return true;
    }

    // Release a pending reservation whose handler refused execution before any
    // HID side effect (e.g. transient ERR_BUSY), so an exact retry executes once
    // idle. Returns false if cancelled (kill switch / OTA) or already finished.
    bool release(const Token &token) {
        if (token.slot >= Capacity) return false;
        Entry &entry = entries_[token.slot];
        if (!entry.used || !entry.pending || entry.revision != token.revision) return false;
        entry.used = false;
        entry.pending = false;
        ++entry.revision;
        return true;
    }

    // Pair with clearing transport queues and the HID cancellation generation.
    // This preserves admitted identities; it does not reset sequence history.
    void cancel_pending() {
        for (Entry &entry : entries_) if (entry.used && entry.pending) {
            copy_status(entry.status, "ERR_CANCELLED");
            entry.pending = false;
            ++entry.revision;
        }
    }
};

} // namespace localkvm_protocol
