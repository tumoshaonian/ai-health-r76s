# R76S Android 14 固件预装

本目录把现有 `com.familyhealth.edge.terminal` 纳入 FriendlyELEC RK3576 Android 14 Tablet 固件。板端仍使用原 APK 的后台服务和配网接口。测试板的产品名为 `aosp_nanopi3`。FriendlyELEC 的 R76S 手册为该产品指定 `device/rockchip/rk3576/nanopim5`。[R76S 固件构建文档](https://wiki.friendlyelec.com/wiki/index.php/NanoPi_R76S/zh#Android系统编译)

## 集成

1. 从板端 Flutter 工程构建 arm64 的 `boardRelease` 未签名候选 APK。该产物供 BSP 签名与验收。

   ```powershell
   cd android_app/android
   .\gradlew.bat -Ptarget-platform=android-arm64 :app:assembleBoardRelease
   ```

2. 把本目录放进 BSP 的 `device/rockchip/rk3576/nanopim5/familyhealth-terminal/`。将上一步产物放入同目录，文件名为 `FamilyHealthTerminal.apk`。在当前 Tablet 产品的产品 makefile 继承该模块的产品配置。

   ```makefile
   $(call inherit-product, device/rockchip/rk3576/nanopim5/familyhealth-terminal/familyhealth_terminal.mk)
   ```

3. 在有权限的 BSP 签名环境中编译。模块用该固件的 `platform` 签名，由系统镜像安装到 `/product/priv-app`。核对同分区内的热点权限白名单位于 `/product/etc/permissions`，运行时权限默认配置位于 `/product/etc/default-permissions`。本板的 `NETWORK_SETTINGS` 和 `NETWORK_STACK` 均由平台签名授予。Android 14 的 Wi-Fi 服务在开关热点时校验网络栈权限。安装位置和白名单负责匹配 `TETHER_PRIVILEGED` 的特权路径。[AOSP 预装配置](https://source.android.com/docs/automotive/unbundled_apps/integration#integrate-a-prebuilt-into-a-system-image) · [AOSP 特权权限白名单](https://source.android.com/docs/core/permissions/perms-allowlist) · [Android 14 Wi-Fi 服务实现](https://android.googlesource.com/platform/packages/modules/Wifi/%2B/refs/heads/android14-release/service/java/com/android/server/wifi/WifiServiceImpl.java)

4. 首轮使用空白测试板或独立启动介质。当前联调板上相同包名的调试 APK 与系统签名不兼容，且板端数据使用设备上的 Android Keystore。若要升级带真实数据的板子，必须先验证数据与身份迁移，再确认刷写方式。[AOSP 签名和更新要求](https://source.android.com/docs/core/ota/sign_builds)

## 验收

- 确认 APK 的包名、arm64 架构和平台签名，并在板上确认 `SYSTEM`、`PRIVILEGED` 标志及以上三项权限。验证实际固件的热点入口可用。
- 使用未认领、无已保存 Wi-Fi 的测试板冷启动。等待后台服务启动并出现 `FamilyHealth-…` 热点。确认手机取得 IP，能打开板端 HTTPS，且 `/v1/setup/status` 显示 `ap_ready` 和 `wifi_configure=true`。
- 用手机 APP 完成选网和提交。验证密码错误能恢复配网热点。正确配网后，手机应能重新发现同一台盒子，用户输入配对码后才能登录。重启盒子并确认它能恢复家庭 Wi-Fi。
- 固件出厂环节需通过授权的厂商工具导出标签材料。`run-as` 导出适用于调试安装包。每台板子的标签材料在初始化后单独导出。
