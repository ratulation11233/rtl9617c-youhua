#!/bin/bash
# ================================================================
# diy-part2.sh —— 默认值定制
#   1) 时区 CST-8 / Asia/Shanghai（含升级保留配置的 uci-defaults）
#   2) 5G WiFi：CN / auto / HE160（不支持 160MHz 时回落）
#   3) 固件版本追加作者与构建时间
#
# 运行目录：上游源码根目录；时机：.config 已写入、make defconfig 之前。
# 写入 .config 的 CONFIG_PACKAGE_* 会由随后的 defconfig 展开。
# ================================================================

set -euo pipefail

WIFI_5G_COUNTRY="${WIFI_5G_COUNTRY:-CN}"
WIFI_5G_CHANNEL="${WIFI_5G_CHANNEL:-auto}"
WIFI_5G_HTMODE="${WIFI_5G_HTMODE:-HE160}"
WIFI_5G_FALLBACK="${WIFI_5G_FALLBACK:-HE80}"
FW_AUTHOR="${FW_AUTHOR:-lu-1991}"
FW_BUILD_TIME="${FW_BUILD_TIME:-}"
FW_DESC_SUFFIX="${FW_DESC_SUFFIX:-}"

echo "=========================================="
echo "默认值定制 (diy-part2.sh)"
echo "5G: country=$WIFI_5G_COUNTRY channel=$WIFI_5G_CHANNEL htmode=$WIFI_5G_HTMODE fallback=$WIFI_5G_FALLBACK"
echo "作者: $FW_AUTHOR"
echo "=========================================="

# 1. 首次开机生成的 /etc/config/system
CFG="package/base-files/files/bin/config_generate"
if [ -f "$CFG" ]; then
  sed -i "s/option timezone.*/option timezone 'CST-8'/" "$CFG"
  sed -i "s/option zonename.*/option zonename 'Asia\/Shanghai'/" "$CFG"
  echo "✅ config_generate 默认时区 -> CST-8 / Asia/Shanghai"
else
  echo "::warning::未找到 $CFG，跳过"
fi

mkdir -p files/etc/uci-defaults
cat > files/etc/uci-defaults/99-timezone-cn <<'EOF'
#!/bin/sh
uci -q batch <<'UCI'
set system.@system[0].zonename='Asia/Shanghai'
set system.@system[0].timezone='CST-8'
commit system
UCI
exit 0
EOF
chmod +x files/etc/uci-defaults/99-timezone-cn
echo "✅ uci-defaults 时区脚本已写入"

# 时区数据库与无线工具（供 LuCI 与运行期能力检测使用）
if [ -f .config ]; then
  for pkg in zoneinfo-asia iw; do
    sed -i "/^CONFIG_PACKAGE_${pkg}=/d; /^# CONFIG_PACKAGE_${pkg} is not set/d" .config
    echo "CONFIG_PACKAGE_${pkg}=y" >> .config
    echo "✅ $pkg 已加入 .config"
  done
fi

# 2a. 编译期：把无线 detect 脚本的 5G 默认信道改为 auto（best effort）
DETECT_SCRIPT=""
for cand in \
  "package/kernel/mac80211/files/lib/wifi/mac80211.sh" \
  "package/kernel/mac80211/files/lib/wifi/mac80211.uc" \
  "package/network/services/hostapd/files/lib/wifi/mac80211.sh"; do
  [ -f "$cand" ] && { DETECT_SCRIPT="$cand"; break; }
done
if [ -n "$DETECT_SCRIPT" ]; then
  sed -i "s/option channel '36'/option channel 'auto'/g; s/option channel='36'/option channel='auto'/g" "$DETECT_SCRIPT"
  echo "✅ detect 脚本 5G 默认信道 -> auto ($DETECT_SCRIPT)"
else
  echo "::warning::未找到无线 detect 脚本，由 uci-defaults 兜底"
fi

# 2b. 运行期：首启强制刷 5G 国家码/信道/频宽，保留配置升级也生效
cat > files/etc/uci-defaults/96-wifi-5g-cn <<UCEOF
#!/bin/sh
COUNTRY='$WIFI_5G_COUNTRY'
CHANNEL='$WIFI_5G_CHANNEL'
HTMODE='$WIFI_5G_HTMODE'
FALLBACK='$WIFI_5G_FALLBACK'

log() { logger -t wifi-5g "\$@"; }

[ -f /etc/config/wireless ] || { command -v wifi >/dev/null 2>&1 && wifi config >/dev/null 2>&1; }
[ -f /etc/config/wireless ] || { log "未找到 /etc/config/wireless，跳过"; exit 0; }

support_160() {
  local phy="\$1"
  [ -z "\$phy" ] && return 1
  command -v iw >/dev/null 2>&1 || return 1
  iw phy "\$phy" info 2>/dev/null | grep -qE '160 MHz|80\+80 MHz' || return 1
  return 0
}

changed=0
for dev in \$(uci -q show wireless 2>/dev/null | grep -F '=wifi-device' | cut -d. -f2 | cut -d= -f1); do
  band=\$(uci -q get wireless.\$dev.band 2>/dev/null)
  hwmode=\$(uci -q get wireless.\$dev.hwmode 2>/dev/null)
  if [ "\$band" != "5g" ]; then
    [ -z "\$band" ] && [ "\$hwmode" = "11a" ] || continue
  fi

  ht="\$HTMODE"
  phy=\$(uci -q get wireless.\$dev.phy 2>/dev/null)
  if [ -n "\$phy" ] && ! support_160 "\$phy"; then
    ht="\$FALLBACK"
    log "\$dev：不支持 160MHz，回落为 \$ht"
  fi

  uci -q set wireless.\$dev.country="\$COUNTRY"
  uci -q set wireless.\$dev.country_ie='1'
  uci -q set wireless.\$dev.channel="\$CHANNEL"
  uci -q set wireless.\$dev.htmode="\$ht"
  log "\$dev：country=\$COUNTRY channel=\$CHANNEL htmode=\$ht"
  changed=1
done

if [ "\$changed" = "1" ]; then
  uci -q commit wireless
  command -v wifi >/dev/null 2>&1 && wifi reload >/dev/null 2>&1 || true
fi
exit 0
UCEOF
chmod +x files/etc/uci-defaults/96-wifi-5g-cn
echo "✅ uci-defaults 5G WiFi 脚本已写入"

if grep -qE '^CONFIG_PACKAGE_(wpad-basic|hostapd-basic)=y' .config 2>/dev/null; then
  echo "::warning::检测到精简版 wpad/hostapd-basic，160MHz 可能不支持"
fi

# 3. 固件版本信息：作者 + 构建时间
[ -z "$FW_BUILD_TIME" ] && FW_BUILD_TIME="$(TZ="${TZ:-Asia/Shanghai}" date '+%Y-%m-%d %H:%M')"
VER_CODE="$(sed -n 's/^CONFIG_VERSION_CODE="\(.*\)"$/\1/p' .config 2>/dev/null || true)"
if [ -n "$VER_CODE" ]; then
  DESC_BODY='%D %V %C'
else
  DESC_BODY='%D %V'
fi
[ -z "$FW_DESC_SUFFIX" ] && FW_DESC_SUFFIX="· ${FW_AUTHOR} · ${FW_BUILD_TIME}"

FW_DESC_LINE="DISTRIB_DESCRIPTION='${DESC_BODY} ${FW_DESC_SUFFIX}'"
OSREL_LINE="OPENWRT_RELEASE=\"${DESC_BODY} ${FW_DESC_SUFFIX}\""
export FW_DESC_LINE OSREL_LINE

RELEASE_TPL="package/base-files/files/etc/openwrt_release"
OSREL_TPL="package/base-files/files/usr/lib/os-release"
# 用环境变量传文本：作者名带 / | # & 也不会破坏语法（sed 会炸）。
# 优先 perl（GitHub runner 自带），本地无 perl 时用 python3 兜底。
replace_line() {
  local file="$1" pattern="$2" value="$3"
  if command -v perl >/dev/null 2>&1; then
    REPLACE_FILE="$file" REPLACE_PATTERN="$pattern" REPLACE_VALUE="$value" \
      perl -i -pe 's/$ENV{REPLACE_PATTERN}/$ENV{REPLACE_VALUE}/' "$file"
  else
    REPLACE_FILE="$file" REPLACE_PATTERN="$pattern" REPLACE_VALUE="$value" \
      python3 -c 'import os,re
p=os.environ["REPLACE_FILE"]
s=open(p,encoding="utf-8").read()
s=re.sub(os.environ["REPLACE_PATTERN"],lambda m:os.environ["REPLACE_VALUE"],s,flags=re.M)
open(p,"w",encoding="utf-8").write(s)'
  fi
}

if [ -f "$RELEASE_TPL" ]; then
  replace_line "$RELEASE_TPL" '^DISTRIB_DESCRIPTION=.*' "$FW_DESC_LINE"
  echo "✅ 固件版本 -> $FW_DESC_LINE"
else
  echo "::warning::未找到 $RELEASE_TPL，固件版本不带构建信息"
fi
if [ -f "$OSREL_TPL" ]; then
  replace_line "$OSREL_TPL" '^OPENWRT_RELEASE=.*' "$OSREL_LINE"
  echo "✅ os-release 已同步"
fi

# ==== 概览页定制已停用（用户要求先刷原生固件测 CPU）====
# 需要恢复时取消下面整段的注释
# # 4. 概览页定制：架构+温度行 / DHCP IPv6 列 / IPv6 开关 / hwstat CGI
# if [ -f "$GITHUB_WORKSPACE/scripts/overview-patch.py" ]; then
#   python3 "$GITHUB_WORKSPACE/scripts/overview-patch.py" "$PWD" || echo "::warning::概览页补丁执行失败（不影响编译）"
# else
#   echo "::warning::未找到 scripts/overview-patch.py"
# fi

# 内核日志级别 4（屏蔽 rtl9617c_ni 读计数器的 INFO 刷屏，保留 ERR 用于排障）
# 注意：TTL 串口上看不到 info/warning 级消息，dmesg/logread 中仍有
mkdir -p files/etc/sysctl.d
cat > files/etc/sysctl.d/99-printk.conf <<'PRINTK'
# 抑制 rtl9617c_ni 每次读 hostpol 计数器的 printk 刷屏
# 级别 4：保留 0-3（EMERG/ALERT/CRIT/ERR），屏蔽 4-7（WARN/NOTICE/INFO/DEBUG）
# 注意：TTL 串口上看不到 info/warning 级消息，dmesg/logread 中仍有
kernel.printk = 4 4 1 7
PRINTK
echo "✅ kernel.printk = 4（抑制 NI 驱动刷屏，保留错误级）"

echo "🎉 diy-part2.sh 完成 (author=$FW_AUTHOR)"
