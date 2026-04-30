# Laser780 预警功能 - 实现计划

## 一、功能需求

1. 添加预警显示区，正常状态绿色，检测到功率输出为0时变红
2. 检测到功率为0后，等待设定时间（UI可调）自动关闭激光器
3. 点击上位机软件"On/OFF"按钮关闭激光器输出
4. 关闭激光器后停止采集运行

## 二、按钮控件信息

- **AutomationId**: `button_OnOFF`
- **Name**: `On/OFF`
- **ControlType**: 按钮 (Button)
- **class**: `WindowsForms10.Window.8.app.0.141b42a_r7_ad1`

## 三、实现步骤

### 步骤1：添加预警显示区 UI
- 在左侧面板添加"预警状态" LabelFrame
- 包含预警状态 Label（绿色/红色背景）
- 显示预警信息文本
- 包含预警延迟时间设置（分钟），默认10分钟，可设置1-60分钟

### 步骤2：添加预警状态变量
- `self.warning_active` - 是否已触发预警
- `self.warning_time` - 触发预警的时间
- `self.warning_delay_minutes` - 预警延迟关闭时间（分钟）
- `self.laser_off_clicked` - 是否已点击关闭按钮

### 步骤3：实现预警检测逻辑
- 在 `_collection_worker` 中每次读取数据后检测
- 如果任何功率计读数为0或None，且尚未触发预警：
  - 设置 `warning_active = True`
  - 记录 `warning_time`
  - 更新UI为红色预警状态
  - 记录日志警告

### 步骤4：实现延迟关闭逻辑
- 在 `_collection_worker` 循环中检测预警状态
- 如果 `warning_active=True` 且 `laser_off_clicked=False`：
  - 计算已过时间 = 当前时间 - warning_time
  - 如果已过时间 >= 设定延迟时间：
    - 调用 `laser_off_button.click()` 关闭激光器
    - 设置 `laser_off_clicked = True`
    - 记录日志

### 步骤5：实现激光器关闭方法
- 在 `Laser780_UIAuto` 类中添加 `laser_off()` 方法
- 通过 `button_OnOFF` 按钮控件点击关闭激光器

### 步骤6：更新状态显示和日志
- 正常状态：绿色文字"状态正常"
- 预警状态：红色文字"功率异常！等待关闭..."
- 已关闭：红色文字"已关闭激光器"

## 四、UI设计

```
[预警状态]
┌─────────────────────────────────┐
│ ⚠ 预警状态: [状态正常] (绿色背景)  │
│   预警延迟: [__] 分钟             │
└─────────────────────────────────┘
```

## 五、代码修改点

1. **Laser780_UIAuto 类** - 添加 `laser_off()` 方法
2. **LaserMeterApp 类**:
   - 添加预警相关变量初始化
   - 添加预警UI组件 `_setup_warning_panel()`
   - 修改 `_collection_worker` 添加预警检测和延迟关闭逻辑
   - 添加 `_trigger_warning()`, `_execute_laser_off()` 等方法

## 六、注意事项

1. 按钮 `IsEnabled: false`，可能需要在点击前先确保按钮可用
2. 预警触发后仍继续采集记录数据
3. 关闭激光器是最终操作，停止后不再恢复
4. 预警延迟时间设置用于给操作员人工干预的机会
