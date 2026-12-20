#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>

namespace netplan {
struct Actions { int attempt=-1; bool raise_ap=false,drop_ap=false,scan=false; };
struct Plan {
    bool connected=false,ap=false,scanning=false;
    int active=-1;
    bool compiled,setup_allowed,trying=false;
    unsigned stored; int pending;
    uint64_t offline_at,connected_at=0,attempt_at=0,scan_at=0,next_scan=0,ap_retry_at=0;
    Plan(uint64_t now,bool has_compiled,unsigned count,bool allow_setup=true):
        compiled(has_compiled),setup_allowed(allow_setup),stored(count>4?4:count),
        pending(first()),offline_at(now) {}
    int first() const { return compiled ? 0 : stored ? 1 : -1; }
    bool valid(int index) const { return (index==0 && compiled) || (index>0 && unsigned(index)<=stored); }
    int successor(int index) const { return index>=0 && unsigned(index)<stored ? index+1 : first(); }
    Actions tick(uint64_t now) {
        Actions out;
        if(connected) {
            if(ap && now-connected_at>=60000) { ap=false; out.drop_ap=true; }
            return out;
        }
        if(setup_allowed && !ap && now>=ap_retry_at && now-offline_at>=45000) {
            ap=true; next_scan=now; out.raise_ap=true; return out;
        }
        if(scanning) {
            if(now-scan_at<3000) return out;
            scanning=false;
        }
        if(trying) {
            if(now-attempt_at<12000) return out;
            pending=successor(active); trying=false; active=-1;
        }
        if(ap && now>=next_scan) {
            scanning=true; scan_at=now; next_scan=now+30000; out.scan=true; return out;
        }
        if(valid(pending)) {
            active=pending; trying=true; attempt_at=now; out.attempt=active;
        }
        return out;
    }
    void got_ip(uint64_t now) {
        if(!connected) connected_at=now;
        connected=true; trying=false; scanning=false;
    }
    void disconnected(uint64_t now) {
        if(!connected) return; // Failed attempts do not restart the 45 s clock.
        connected=false; offline_at=now; trying=false; scanning=false; active=-1; pending=first();
    }
    void scan_result(uint64_t) { scanning=false; }
    void ap_failed(uint64_t now) { ap=false; ap_retry_at=now+5000; }
    void request(int index,uint64_t now) {
        if(!valid(index)) return;
        if(connected) offline_at=now;
        connected=false; trying=false; scanning=false; active=-1; pending=index; next_scan=now+30000;
    }
    void networks(bool has_compiled,unsigned count,uint64_t now) {
        compiled=has_compiled; stored=count>4?4:count;
        if(first()>=0) request(first(),now);
        else { disconnected(now); active=pending=-1; trying=false; }
    }
};
struct Network { char ssid[33]={},password[64]={}; };
inline bool valid_network(const char *ssid,size_t n,const char *password,size_t m) {
    if(!n || n>32 || (m && (m<8 || m>63))) return false;
    for(size_t i=0;i<n;++i) if(!ssid[i]) return false;
    for(size_t i=0;i<m;++i) if(uint8_t(password[i])<32 || uint8_t(password[i])>126) return false;
    return true;
}
struct Networks {
    Network entries[4]; unsigned count=0;
    int save(const char *ssid,const char *password) {
        const size_t n=strlen(ssid), m=strlen(password);
        if(!valid_network(ssid,n,password,m)) return -1;
        unsigned index=0;
        while(index<count && strcmp(entries[index].ssid,ssid)) ++index;
        if(index==4) return -1;
        entries[index]=Network{};
        memcpy(entries[index].ssid,ssid,n); memcpy(entries[index].password,password,m);
        if(index==count) ++count;
        return int(index)+1;
    }
    bool forget(unsigned index) {
        if(!index || index>count) return false;
        for(unsigned i=index;i<count;++i) entries[i-1]=entries[i];
        entries[--count]=Network{}; return true;
    }
};
struct Saved { uint32_t version=1,count=0; Network entries[4]; };
inline bool restore(const Saved &blob,size_t size,Networks &out) {
    if(size!=sizeof(blob) || blob.version!=1 || blob.count>4) return false;
    Networks checked;
    for(unsigned i=0;i<blob.count;++i) {
        const Network &n=blob.entries[i];
        if(!memchr(n.ssid,0,sizeof(n.ssid)) || !memchr(n.password,0,sizeof(n.password))) return false;
        if(checked.save(n.ssid,n.password)!=int(i)+1) return false;
    }
    out=checked; return true;
}
inline bool valid_token(const char *token) {
    if(strlen(token)!=64) return false;
    for(unsigned i=0;i<64;++i) if(!((token[i]>='0' && token[i]<='9') ||
        (token[i]>='a' && token[i]<='f') || (token[i]>='A' && token[i]<='F'))) return false;
    return true;
}
struct Form { Network network; unsigned index=0; };
inline void wipe(void *data,size_t size) {
    volatile unsigned char *p=static_cast<volatile unsigned char*>(data);
    while(size--) *p++=0;
}
struct Wiper {
    void *data; size_t size;
    Wiper(void *p,size_t n):data(p),size(n) {}
    Wiper(const Wiper &)=delete;
    Wiper &operator=(const Wiper &)=delete;
    ~Wiper() { wipe(data,size); }
};
inline int hex(char c) {
    return c>='0' && c<='9' ? c-'0' : c>='a' && c<='f' ? c-'a'+10 : c>='A' && c<='F' ? c-'A'+10 : -1;
}
inline bool decode(const char *raw,size_t length,char *out,size_t capacity) {
    size_t used=0;
    for(size_t i=0;i<length;++i) {
        char c=raw[i];
        if(c=='%') {
            if(i+2>=length || hex(raw[i+1])<0 || hex(raw[i+2])<0) return false;
            c=char(hex(raw[i+1])*16+hex(raw[i+2])); i+=2;
        } else if(c=='+') c=' ';
        if(!c || used+1>=capacity) return false;
        out[used++]=c;
    }
    out[used]=0; return true;
}
inline bool parse_form(const char *body,size_t size,bool forget,Form &out) {
    if(!size || size>512) return false;
    Form result; Wiper wipe_result(&result,sizeof(result));
    bool ssid=false,password=false,index=false;
    for(size_t at=0;at<size;) {
        size_t end=at; while(end<size && body[end]!='&') ++end;
        size_t equal=at; while(equal<end && body[equal]!='=') ++equal;
        char key[9];
        if(equal==end || !decode(body+at,equal-at,key,sizeof(key))) return false;
        const char *value=body+equal+1; const size_t n=end-equal-1;
        if(!forget && !strcmp(key,"ssid") && !ssid) {
            ssid=true; if(!decode(value,n,result.network.ssid,sizeof(result.network.ssid))) return false;
        } else if(!forget && !strcmp(key,"password") && !password) {
            password=true; if(!decode(value,n,result.network.password,sizeof(result.network.password))) return false;
        } else if(forget && !strcmp(key,"index") && !index) {
            char number[2]; index=true;
            if(!decode(value,n,number,sizeof(number)) || number[0]<'1' || number[0]>'4') return false;
            result.index=unsigned(number[0]-'0');
        } else return false;
        if(end+1==size) return false;
        at=end+1;
    }
    if(forget ? !index : (!ssid || !password || !valid_network(result.network.ssid,strlen(result.network.ssid),
        result.network.password,strlen(result.network.password)))) return false;
    out=result; return true;
}
inline bool extract_ipv4(int family,const void *addr,size_t length,uint32_t &out) {
    if(!addr) return false;
    if(family==4 && length>=4) { memcpy(&out,addr,4); return true; }
    if(family==6 && length>=16) {
        static const uint8_t mapped[12]={0,0,0,0,0,0,0,0,0,0,0xff,0xff};
        const uint8_t *bytes=static_cast<const uint8_t*>(addr);
        if(memcmp(bytes,mapped,12)!=0) return false;
        memcpy(&out,bytes+12,4); return true;
    }
    return false;
}
inline bool local_is_ap(uint32_t local,uint32_t ap,bool enabled) { return enabled && ap && local==ap; }
inline bool peer_in_ap_subnet(uint32_t peer,uint32_t ap,uint32_t netmask) {
    return ap && netmask && peer && (peer&netmask)==(ap&netmask);
}
inline bool ap_peer_allowed(uint32_t local,uint32_t peer,uint32_t ap,uint32_t netmask,bool enabled) {
    return local_is_ap(local,ap,enabled) && peer_in_ap_subnet(peer,ap,netmask);
}
inline void format_ipv4(uint32_t network_order_ip,char (&out)[16]) {
    uint8_t b[4]; memcpy(b,&network_order_ip,4);
    snprintf(out,sizeof(out),"%u.%u.%u.%u",unsigned(b[0]),unsigned(b[1]),unsigned(b[2]),unsigned(b[3]));
}
inline bool host_matches_ap(const char *host,const char *ap_ip) {
    if(!host || !ap_ip || !*ap_ip) return false;
    const size_t n=strlen(ap_ip);
    if(strncmp(host,ap_ip,n)!=0) return false;
    return host[n]==0 || strcmp(host+n,":80")==0;
}
inline bool has_http_scheme(const char *s) {
    return s && (s[0]=='h' || s[0]=='H') && (s[1]=='t' || s[1]=='T') &&
        (s[2]=='t' || s[2]=='T') && (s[3]=='p' || s[3]=='P') &&
        s[4]==':' && s[5]=='/' && s[6]=='/';
}
inline bool origin_matches_ap(const char *origin,const char *ap_ip) {
    return has_http_scheme(origin) && host_matches_ap(origin+7,ap_ip);
}
inline bool referer_matches_ap(const char *referer,const char *ap_ip) {
    if(!has_http_scheme(referer) || !ap_ip || !*ap_ip) return false;
    const char *host=referer+7;
    const size_t n=strlen(ap_ip);
    if(strncmp(host,ap_ip,n)!=0) return false;
    const char *rest=host+n;
    if(strncmp(rest,":80",3)==0) rest+=3;
    return *rest==0 || *rest=='/';
}
inline bool same_origin_post(const char *host,const char *origin,const char *referer,const char *ap_ip) {
    if(!host_matches_ap(host,ap_ip)) return false;
    if(origin!=nullptr && !origin_matches_ap(origin,ap_ip)) return false;
    if(referer!=nullptr && !referer_matches_ap(referer,ap_ip)) return false;
    return true;
}
struct Text {
    char *data; size_t capacity,used=0; bool ok=true;
    Text(char *out,size_t size):data(out),capacity(size) { if(size) *out=0; }
    void append(const char *text) {
        const size_t n=strlen(text);
        if(!ok || !capacity || n>=capacity-used) { ok=false; if(capacity) data[capacity-1]=0; return; }
        memcpy(data+used,text,n+1); used+=n;
    }
    void html(const char *text) {
        for(;*text;++text) {
            switch(*text) {
                case '&': append("&amp;"); break; case '<': append("&lt;"); break;
                case '>': append("&gt;"); break; case '"': append("&quot;"); break;
                case '\'': append("&#39;"); break;
                default: {
                    char encoded[9];
                    if(uint8_t(*text)<32 || uint8_t(*text)==127) snprintf(encoded,sizeof(encoded),"&#x%02x;",unsigned(uint8_t(*text)));
                    else { encoded[0]=*text; encoded[1]=0; }
                    append(encoded);
                }
            }
        }
    }
    void json(const char *text) {
        append("\"");
        for(;*text;++text) {
            char encoded[9];
            if(uint8_t(*text)<32) snprintf(encoded,sizeof(encoded),"\\u%04x",unsigned(uint8_t(*text)));
            else if(*text=='"' || *text=='\\') { encoded[0]='\\'; encoded[1]=*text; encoded[2]=0; }
            else { encoded[0]=*text; encoded[1]=0; }
            append(encoded);
        }
        append("\"");
    }
};
}
