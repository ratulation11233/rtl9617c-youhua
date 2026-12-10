#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
概览页定制（编译期注入）
用  法: python3 overview-patch.py <源码根目录>
作用:
  1) 给 status/include/10_system.js 打补丁：架构行显示 核心数/频率/温度，CPU 使用率取 1 秒窗口
  2) 给 status/include/40_dhcp.js  打补丁：DHCP 租约表加 IPv6 地址列
  3) 给 view/system/system.js      打补丁：加「在状态页显示 IPv6 地址」开关
  4) 写入 files/www/cgi-bin/hwstat（CGI，输出架构/温度/CPU%/主机清单）
  5) 写入 files/etc/uci-defaults/97-luci-ipv6（默认打开 show_client_ipv6）
幂等：重复执行不会重复插入；锚点缺失时只告警不中断编译。
"""
import os
import re
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
WARN = []


def find(name, *hints):
    for base, _dirs, files in os.walk(os.path.join(ROOT, "feeds")):
        if name in files and all(h in base for h in hints):
            return os.path.join(base, name)
    return None


def patch(path, pairs):
    if not path or not os.path.isfile(path):
        WARN.append("未找到文件")
        return False
    s = open(path, encoding="utf-8", errors="replace").read()
    orig = s
    for anchor, repl in pairs:
        if repl in s:            # 已打过
            continue
        if anchor not in s:
            WARN.append("%s 锚点缺失: %s" % (os.path.basename(path), anchor[:40]))
            continue
        s = s.replace(anchor, repl, 1)
    if s != orig:
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        return True
    return os.path.isfile(path)


# ---------------- 1. 10_system.js ----------------
p1 = find("10_system.js", "status", "include")
if p1:
    patch(p1, [
        ("var callTempInfo=rpc.declare({object:'luci',method:'getTempInfo'});",
         "var callTempInfo=rpc.declare({object:'luci',method:'getTempInfo'});"
         "var callHwStat=function(){return fetch('/cgi-bin/hwstat',{credentials:'same-origin',cache:'no-store'})"
         ".then(function(r){return r.ok?r.json():null;}).catch(function(){return null;});};"),
        ("uci.load('system')]);", "uci.load('system'),callHwStat()]);"),
        ("var boardinfo=data[0]",
         "var hwstat=data[9];var boardinfo=data[0]"),
        ("_('Architecture'),cpuinfo.cpuinfo||boardinfo.system",
         "_('Architecture'),(function(){var base=cpuinfo.cpuinfo||boardinfo.system;if(!hwstat)return base;"
         "var pre=(hwstat.arch==='aarch64'||hwstat.arch==='arm64')?'ARMv8 ':'';"
         "return '%s%s × %d (%dMHz, %.1f°C)'.format(pre,hwstat.part||base,hwstat.cores||0,"
         "hwstat.freq_mhz||0,hwstat.temp_c||0);})()"),
        ("_('CPU usage (%)'),cpuusage.cpuusage",
         "_('CPU usage (%)'),(hwstat&&hwstat.cpu_pct!=null)?(hwstat.cpu_pct+'%'):cpuusage.cpuusage"),
    ])
    print("[overview] 10_system.js  ->", p1)

# ---------------- 2. 40_dhcp.js ----------------
p2 = find("40_dhcp.js", "status", "include")
if p2:
    patch(p2, [
        ("renderLeases(dhcp_leases,host_hints,macaddr){",
         "renderLeases(dhcp_leases,host_hints,macaddr){"
         "const SHOW6=uci.get('luci','main','show_client_ipv6')==='1';"
         "const V6CELL=mac=>{const h=(host_hints&&host_hints.hosts)?host_hints.hosts[(mac||'').toUpperCase()]:null;"
         "const arr=(h&&Array.isArray(h.ip6addrs)?h.ip6addrs:[]).map(a=>a.replace(/\\/128$/,''));"
         "return E('td',{'class':'td'},arr.length?arr.map(a=>E('div',{},a)):['-']);};"),
        ("E('th',{'class':'th'},_('MAC address'))",
         "E('th',{'class':'th'},_('MAC address')),SHOW6?E('th',{'class':'th'},_('IPv6 地址')):E([])"),
        ("lease.duid||'-',lease.iaid||'-',exp,];",
         "SHOW6?V6CELL(lease.macaddr):E([]),lease.duid||'-',lease.iaid||'-',exp,];"),
        ("L.resolveDefault(uci.load('dhcp'))",
         "L.resolveDefault(uci.load('dhcp')),uci.load('luci')"),
    ])
    print("[overview] 40_dhcp.js    ->", p2)

# ---------------- 3. system.js ----------------
p3 = find("system.js", "view", "system")
if p3:
    patch(p3, [
        ("o.ucioption='tablefilters';",
         "o.ucioption='tablefilters';"
         "o=s.taboption('language',form.Flag,'_client_ipv6',_('在状态页显示 IPv6 地址'));"
         "o.default=o.disabled;o.uciconfig='luci';o.ucisection='main';o.ucioption='show_client_ipv6';"),
    ])
    print("[overview] system.js      ->", p3)

# ---------------- 4. hwstat CGI ----------------
HWSTAT = r'''#!/bin/sh
# /www/cgi-bin/hwstat —— 概览页：架构/核心/频率/温度/CPU% + 主机清单（可选 IPv6）
printf 'Content-Type: application/json\r\nCache-Control: no-store\r\n\r\n'

arch=$(uname -m)
cores=$(grep -c '^processor' /proc/cpuinfo 2>/dev/null)
[ -z "$cores" ] && cores=0

model=$(sed -n 's/^model name[[:space:]]*:[[:space:]]*//p' /proc/cpuinfo 2>/dev/null | head -n1)
[ -z "$model" ] && model=$arch

partraw=$(sed -n 's/^CPU part[[:space:]]*:[[:space:]]*//p' /proc/cpuinfo 2>/dev/null | head -n1)
case "$partraw" in
	0xd03) part="Cortex-A53" ;;
	0xd05) part="Cortex-A55" ;;
	0xd07) part="Cortex-A57" ;;
	0xd08) part="Cortex-A72" ;;
	0xd0b) part="Cortex-A76" ;;
	0xd0c) part="Cortex-A65" ;;
	0xd40) part="Neoverse-V1" ;;
	*) part="" ;;
esac
[ -z "$part" ] && part="$model"

raw=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null)
[ -z "$raw" ] && raw=0
temp=$(awk "BEGIN{printf \"%.1f\", $raw/1000}")

freq=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null)
[ -z "$freq" ] && freq=0
freqmhz=$((freq / 1000))
gov=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)

wan6=$(ip -6 addr show dev pppoe-wan 2>/dev/null | sed -n 's/.*inet6 \([0-9a-fA-F:]*\)\/.*/\1/p' | grep -v '^fe80' | head -n1)
[ -z "$wan6" ] && wan6=$(ip -6 addr show dev wan 2>/dev/null | sed -n 's/.*inet6 \([0-9a-fA-F:]*\)\/.*/\1/p' | grep -v '^fe80' | head -n1)
lan6=$(ip -6 addr show dev br-lan 2>/dev/null | sed -n 's/.*inet6 \([0-9a-fA-F:]*\)\/.*/\1/p' | grep -v '^fe80' | tr '\n' ' ' | sed 's/ $//')

show6=$(uci -q get luci.main.show_client_ipv6 2>/dev/null)
[ "$show6" = "1" ] || show6=0

s1=$(grep '^cpu ' /proc/stat)
sleep 1
s2=$(grep '^cpu ' /proc/stat)
cpu_pct=$(printf '%s\n' "$s1" | awk -v s2="$s2" '{split(s2,q," ");
	b=(q[2]+q[3]+q[4]+q[7]+q[8])-($2+$3+$4+$7+$8);
	i=q[5]-$5;
	printf "%d", (b+i>0)?100*b/(b+i):0}')
[ -z "$cpu_pct" ] && cpu_pct=0

esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }

state_of() {
	st=$(ip neigh show "$1" 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="REACHABLE"||$i=="DELAY"||$i=="PROBE"||$i=="STALE"){print $i; exit}}')
	[ -z "$st" ] && st=OFFLINE
	printf '%s' "$st"
}

if [ "$show6" = "1" ]; then
	ip6map=$(ip -6 neigh show dev br-lan 2>/dev/null | awk '{ip=$1; mac=""; for(i=1;i<=NF;i++) if($i=="lladdr") mac=$(i+1); if(mac!="" && ip !~ /^fe80/) print mac" "ip}')
fi

hosts=""
online=0
total=0
has6=0

if [ -f /tmp/dhcp.leases ]; then
	while read -r exp mac ip name clientid; do
		[ -z "$ip" ] && continue
		[ "$name" = "*" ] && name=""
		[ -z "$name" ] && name="$ip"
		lowmac=$(printf '%s' "$mac" | tr 'A-Z' 'a-z')
		st=$(state_of "$ip")
		[ "$st" != "OFFLINE" ] && online=$((online + 1))
		total=$((total + 1))

		ip6=""
		if [ "$show6" = "1" ]; then
			ip6=$(printf '%s\n' "$ip6map" | awk -v m="$lowmac" '$1==m {print $2}' | tr '\n' ' ')
			ip6=$(printf '%s' "$ip6" | sed 's/ $//')
		fi

		if [ -n "$ip6" ]; then
			has6=1
			entry="{\"name\":\"$(esc "$name")\",\"ip\":\"$ip\",\"mac\":\"$mac\",\"state\":\"$st\",\"ip6\":\"$(esc "$ip6")\"}"
		else
			entry="{\"name\":\"$(esc "$name")\",\"ip\":\"$ip\",\"mac\":\"$mac\",\"state\":\"$st\"}"
		fi
		hosts="$hosts${hosts:+,}$entry"
	done < /tmp/dhcp.leases
fi

printf '{"arch":"%s","cores":%s,"model":"%s","part":"%s","temp_c":%s,"freq_mhz":%s,"governor":"%s","cpu_pct":%s,"show_ipv6":%s,"has_ipv6":%s,"hosts_total":%s,"hosts_online":%s,"hosts":[%s],"wan6":"%s","lan6":"%s"}\n' \
	"$arch" "$cores" "$(esc "$model")" "$(esc "$part")" "$temp" "$freqmhz" "$gov" "$cpu_pct" "$show6" "$has6" "$total" "$online" "$hosts" "$(esc "$wan6")" "$(esc "$lan6")"
'''

need_www = True
d = os.path.join(ROOT, "files", "www", "cgi-bin")
os.makedirs(d, exist_ok=True)
open(os.path.join(d, "hwstat"), "w", encoding="utf-8", newline="\n").write(HWSTAT)
os.chmod(os.path.join(d, "hwstat"), 0o755)
print("[overview] files/www/cgi-bin/hwstat 已写入")

# ---------------- 5. uci-defaults：默认打开 IPv6 列 ----------------
d2 = os.path.join(ROOT, "files", "etc", "uci-defaults")
os.makedirs(d2, exist_ok=True)
UCI = ("#!/bin/sh\n"
       "[ -n \"$IPKG_INSTROOT\" ] && exit 0\n"
       "uci -q batch <<'UCI'\n"
       "set luci.main.show_client_ipv6='1'\n"
       "commit luci\n"
       "UCI\n"
       "exit 0\n")
p = os.path.join(d2, "97-luci-ipv6")
open(p, "w", encoding="utf-8", newline="\n").write(UCI)
os.chmod(p, 0o755)
print("[overview] files/etc/uci-defaults/97-luci-ipv6 已写入")

if WARN:
    for w in WARN:
        print("::warning::overview-patch: " + w)
else:
    print("[overview] 全部补丁应用完成")
