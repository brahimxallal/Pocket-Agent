#include "netplan.h"
#include <iostream>
#include <stdexcept>
#include <string>
#define CHECK(expr) do { if(!(expr)) throw std::runtime_error(#expr); } while(false)

static void transitions(const std::string &test) {
    netplan::Plan p(0,true,4);
    if(test=="order") {
        CHECK(p.tick(0).attempt==0);
        CHECK(p.tick(11999).attempt==-1);
        CHECK(p.tick(12000).attempt==1);
        CHECK(p.tick(24000).attempt==2);
        CHECK(p.tick(36000).attempt==3);
        CHECK(p.tick(44999).raise_ap==false);
        CHECK(p.tick(45000).raise_ap && p.ap);
        CHECK(p.tick(48000).scan && p.scanning);
        CHECK(p.tick(48001).attempt==-1);
        p.scan_result(48500); CHECK(p.tick(48500).attempt==4);
        CHECK(p.tick(60500).attempt==0); // retry continues with AP up
    } else if(test=="offline_clock") {
        p.tick(0); p.disconnected(5000); p.disconnected(30000);
        CHECK(!p.tick(44999).raise_ap && p.tick(45000).raise_ap);
        p.got_ip(46000); CHECK(p.connected);
        CHECK(!p.tick(105999).drop_ap && p.tick(106000).drop_ap && !p.ap);
        p.disconnected(110000); CHECK(!p.connected);
        CHECK(!p.tick(154999).raise_ap && p.tick(155000).raise_ap);
    } else if(test=="flap") {
        p.tick(0); p.got_ip(44000); CHECK(!p.tick(45000).raise_ap);
        p.disconnected(50000); CHECK(!p.tick(94999).raise_ap && p.tick(95000).raise_ap);
        p.got_ip(96000); p.disconnected(155999); CHECK(!p.tick(156000).drop_ap);
        p.got_ip(160000); CHECK(!p.tick(219999).drop_ap && p.tick(220000).drop_ap);
    } else if(test=="scan_timeout") {
        p.tick(0); p.tick(45000); CHECK(p.tick(45001).scan);
        CHECK(p.tick(48000).attempt==-1 && p.tick(48001).attempt==1);
        CHECK(!p.scanning);
        p.scan_result(48002); CHECK(p.tick(48002).attempt==-1); // late scan event
    } else if(test=="save_forget") {
        p.tick(0); p.got_ip(10); p.request(3,20);
        CHECK(!p.connected && p.tick(20).attempt==3);
        p.networks(true,1,30); CHECK(p.tick(30).attempt==0);
        CHECK(p.tick(12030).attempt==1 && p.tick(24030).attempt==0);
        p.request(4,25000); CHECK(p.tick(25000).attempt==-1); // out of range ignored
    } else if(test=="empty_and_clock") {
        netplan::Plan empty(0,false,0); CHECK(empty.tick(0).attempt==-1);
        CHECK(empty.tick(45000).raise_ap);
        netplan::Plan stored(0,false,2); CHECK(stored.tick(0).attempt==1);
        CHECK(stored.tick(12000).attempt==2 && stored.tick(24000).attempt==1);
        const uint64_t boot=0xfffffff0ULL;
        netplan::Plan large(boot,true,0); CHECK(large.tick(boot).attempt==0);
        CHECK(!large.tick(boot+44999).raise_ap && large.tick(boot+45000).raise_ap);
        netplan::Plan disabled(0,true,0,false); disabled.tick(0);
        CHECK(!disabled.tick(45000).raise_ap && !disabled.ap);
    } else if(test=="ap_failure") {
        p.tick(0); CHECK(p.tick(45000).raise_ap); p.ap_failed(45000);
        CHECK(!p.ap && p.tick(45001).attempt==1); // station is not starved by AP failure
        CHECK(!p.tick(49999).raise_ap && p.tick(50000).raise_ap);
    } else throw std::runtime_error("unknown transition test");
}
static void credentials() {
    CHECK(netplan::valid_network("one",3,"",0));
    CHECK(netplan::valid_network("one",3,"12345678",8));
    CHECK(!netplan::valid_network("",0,"",0));
    CHECK(!netplan::valid_network("one",3,"1234567",7));
    CHECK(!netplan::valid_network("a\0b",3,"12345678",8));
    CHECK(!netplan::valid_network("one",3,"1234567\n",8));
    std::string ssid(32,'s'), password(63,'p');
    CHECK(netplan::valid_network(ssid.data(),ssid.size(),password.data(),password.size()));
    CHECK(!netplan::valid_network(ssid.data(),33,password.data(),password.size()));
    CHECK(!netplan::valid_network(ssid.data(),32,password.data(),64));
    CHECK(!netplan::valid_network("one",3,"1234567\x7f",8));
    CHECK(netplan::valid_network("caf\xc3\xa9",5,"1234 678",8));
    netplan::Networks store;
    CHECK(store.save("one","12345678")==1 && store.count==1);
    CHECK(store.save("one","87654321")==1 && store.count==1);
    CHECK(!strcmp(store.entries[0].password,"87654321"));
    CHECK(store.save("two","")==2 && store.save("three","")==3 && store.save("four","")==4);
    CHECK(store.save("five","")==-1 && store.count==4);
    CHECK(!store.forget(0) && !store.forget(5));
    CHECK(store.forget(2) && store.count==3 && !strcmp(store.entries[1].ssid,"three"));
    CHECK(store.entries[3].ssid[0]==0 && store.entries[3].password[0]==0);
}
static void persistence() {
    netplan::Networks saved,loaded;
    saved.save("one","12345678"); saved.save("two","");
    netplan::Saved blob; blob.count=saved.count; memcpy(blob.entries,saved.entries,sizeof(blob.entries));
    CHECK(netplan::restore(blob,sizeof(blob),loaded) && loaded.count==2);
    CHECK(!strcmp(loaded.entries[1].ssid,"two"));
    CHECK(!netplan::restore(blob,sizeof(blob)-1,loaded));
    blob.count=5; CHECK(!netplan::restore(blob,sizeof(blob),loaded)); blob.count=2;
    blob.version=2; CHECK(!netplan::restore(blob,sizeof(blob),loaded)); blob.version=1;
    memset(blob.entries[1].password,'p',sizeof(blob.entries[1].password));
    CHECK(!netplan::restore(blob,sizeof(blob),loaded));
    blob.entries[1]=blob.entries[0]; CHECK(!netplan::restore(blob,sizeof(blob),loaded));
    CHECK(!netplan::valid_token("") && !netplan::valid_token("not-a-token"));
    std::string token(64,'a'); CHECK(netplan::valid_token(token.c_str()));
    token[5]='z'; CHECK(!netplan::valid_token(token.c_str()));
}
static void form() {
    netplan::Form f;
    const auto save=[&](const std::string &s) { return netplan::parse_form(s.data(),s.size(),false,f); };
    CHECK(save("ssid=My+WiFi&password=1234%265678"));
    CHECK(!strcmp(f.network.ssid,"My WiFi") && !strcmp(f.network.password,"1234&5678"));
    CHECK(save("password=&ssid=caf%C3%A9") && strlen(f.network.ssid)==5);
    for(const char *bad:{"", "ssid=x", "ssid=x&password", "ssid=x&password=short", "ssid=&password=",
        "ssid=x&password=&password=", "ssid=x&password=&extra=1", "ssid=x%00y&password=", "ssid=x%2&password=",
        "ssid=x%GG&password=", "ssid=x&password=1234567%0a", "ssid=x&password=&", "&ssid=x&password="}) CHECK(!save(bad));
    CHECK(!save(std::string(513,'x')));
    CHECK(save("ssid="+std::string(32,'x')+"&password="+std::string(63,'p')));
    CHECK(!save("ssid="+std::string(33,'x')+"&password="));
    CHECK(!save("ssid=x&password="+std::string(64,'p')));
    CHECK(netplan::parse_form("index=4",7,true,f) && f.index==4);
    for(const char *bad:{"index=0", "index=5", "index=01", "index=1&index=2", "index=1&password=x", "index=%00"})
        CHECK(!netplan::parse_form(bad,strlen(bad),true,f));
}
static void output() {
    char out[128]; netplan::Text html(out,sizeof(out)); html.html("<a&\"'>");
    CHECK(html.ok && !strcmp(out,"&lt;a&amp;&quot;&#39;&gt;"));
    char short_out[4]; netplan::Text small(short_out,sizeof(short_out)); small.html("<");
    CHECK(!small.ok && short_out[sizeof(short_out)-1]==0);
    netplan::Text json(out,sizeof(out)); json.json("a\"\\\n");
    CHECK(json.ok && !strcmp(out,"\"a\\\"\\\\\\u000a\""));
    CHECK(netplan::local_is_ap(1,1,true));
    CHECK(!netplan::local_is_ap(2,1,true) && !netplan::local_is_ap(1,1,false) && !netplan::local_is_ap(0,0,true));
}
int main(int argc,char **argv) {
    try {
        CHECK(argc==2);
        if(std::string(argv[1])=="credentials") credentials();
        else if(std::string(argv[1])=="persistence") persistence();
        else if(std::string(argv[1])=="form") form();
        else if(std::string(argv[1])=="output") output();
        else transitions(argv[1]);
        return 0;
    } catch(const std::exception &e) { std::cerr << e.what() << '\n'; return 1; }
}
