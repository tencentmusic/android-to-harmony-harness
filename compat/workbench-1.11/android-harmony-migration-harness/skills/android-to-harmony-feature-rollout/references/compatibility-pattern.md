# 能力缺口兼容模板

只在 Harmony 播放器、SDK 或宿主接口缺失/不完整时读取本文件。

## 代码布局

把兼容逻辑集中在 Adapter，保持以下顺序：

```ts
export class FeaturePlayerAdapter {
  static switchCapability(player: Player, request: CapabilityRequest): void {
    // Android 正确实现：Controller.getInstance().switchCapability(
    //   request.source, request.mode, request.targetLine, request.layout, callback)
    // TODO 江全海：Harmony Player 需要提供 switchCapability(source、mode、targetLine、layout、callback)，
    // 回调需区分成功、失败和取消，并保证播放器状态可继续查询。
    // player.switchCapability(
    //   request.source, request.mode, request.targetLine, request.layout, callback)

    // 当前 Harmony 兼容方式；播放器正确能力接入后注释本段。
    player.stopPlay()
    player.startPlay(request.fallbackStream)
  }
}
```

根据真实 Android 代码替换示例方法与参数。注释中的 Android 调用应足以让接入者恢复语义，不能只写“参考 Android”。

## 同一动作存在多种 Android 分支

分别保留每个分支，不把参数合并丢失。例如：

```ts
if (sameSource) {
  // Android：switchQuality(entity, definition, targetLine, targetLayout, callback)
  // TODO 江全海：Harmony 需要同源切清晰度方法，保留 definition/line/layout/callback 语义。
  // player.switchQuality(definition, targetLine, targetLayout, callback)
} else {
  // Android：extra.cameraId = cameraId; extra.rate = rate; open(streamType, true)
  // TODO 江全海：Harmony 需要 cameraId/rate 扩展参数，并支持 changeSource=true 重开流。
  // player.open(streamType, true, extra)
}

// 当前 Harmony 兼容方式；正确方法接入后注释本段。
player.stopPlay()
player.startPlay(defaultStream)
```

## TODO 写法

一条 TODO 必须回答四件事：

1. 谁提供能力。
2. 需要什么方法。
3. 需要哪些输入和回调语义。
4. 能力到位后替换哪段降级代码。

用户指定负责人时逐字使用。未指定时写 `TODO 待确认负责人`，并在最终报告列为人工确认点。

## 安全检查

- 降级不会绕过付费、权限或房间准入。
- 快速重复点击不会并发执行多个 stop/start 或 open。
- 退出、滑房和销毁时取消旧请求，旧回调不能污染新房间。
- 降级失败进入可恢复状态，并记录足够日志。
- 正确方法放开后可以删除/注释降级段，而不需要改 View。
- 验收用例区分“当前降级可用”和“最终能力等价”。
- Adapter 必须存在真实调用方；只有未调用的方法不能报告为降级可用。
- fallback 只返回其真实结果。重拉默认流不能更新目标机位/清晰度选中态，也不能显示目标切换成功。
