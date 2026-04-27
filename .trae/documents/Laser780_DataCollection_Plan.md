# Laser780 数据采集程序 - 实现计划

## 一、程序功能概述

实现一个综合数据采集程序，同时从两个数据源同步读取数据：
1. **上位机软件 (Preci-Seed.exe)**：读取激光器相关参数（电流、温度、功率等）
2. **功率计软件 (OpticalPowerMeter.exe)**：读取功率计数据

## 二、参考文件分析

### 2.1 Laser780UIAuto.py - 上位机数据读取类
- `Laser780_UIAuto` 类使用 pywinauto (win32 backend) 连接 Preci-Seed.exe
- 读取方法：`Current1_Act()`, `Current2_Act()`, `Temperature_Act()`, `Diode1_Temp()`, `Power1()`, `Power2()`, `Power()`, `Box_Temp()`
- 连接方式：优先连接已运行实例，若无则启动新实例

### 2.2 power.py - 功率计数据读取
- 使用 pywinauto (uia backend) 连接 OpticalPowerMeter.exe
- 使用 `data_item.element_info.name` 直接读取数值
- 读取频率：可配置（默认1Hz）

### 2.3 APE_Pulse.py - 前端UI参考
- tkinter 界面，使用 PanedWindow 左右分栏布局
- 左侧：控制面板（文件设置、采集参数、按钮、状态信息）
- 右侧：日志显示区域
- threading 实现后台数据采集
- 动态补偿睡眠时间实现精确间隔采集

## 三、程序架构设计

### 3.1 整体架构
```
main.py
├── LaserMeterApp (主应用类)
│   ├── _setup_ui() - UI布局
│   ├── _setup_left_panel() - 左侧控制面板
│   ├── _setup_right_panel() - 右侧日志面板
│   ├── _start_collection() - 开始采集
│   ├── _collection_worker() - 采集工作线程
│   ├── _stop_collection() - 停止采集
│   └── _on_closing() - 窗口关闭处理
├── Laser780_UIAuto (上位机数据读取类 - 复用现有)
└── PowerReader (功率计读取类 - 新建)
```

### 3.2 数据模型
```python
采集数据结构：
{
    "timestamp": "YYYY-MM-DD HH:MM:SS",
    "current1": float,
    "current2": float,
    "temperature": float,
    "diode1_temp": float,
    "power1": float,
    "power2": float,
    "power": float,
    "box_temp": float,
    "optical_power": float  # 功率计数据
}
```

## 四、UI设计

### 4.1 左侧控制面板
- **文件设置**：
  - 保存路径输入框 + 浏览按钮
- **上位机设置**：
  - 上位机软件路径（默认：`D:\Coding\Project\Laser780\host\Preci-Seed.exe`）
  - 窗口标题正则（默认：`.*Preci_FECL_AMP_SHG.*`）
- **功率计设置**：
  - 功率计软件路径（默认：`D:\Program Files (x86)\LBTEK\OpticalPowerMeter\OpticalPowerMeter.exe`）
- **采集参数**：
  - 运行时间（小时）：1-168小时
  - 采集间隔（秒）：1-60秒
- **控制按钮**：
  - 开始采集（绿色）
  - 停止采集（红色，初始禁用）
- **状态信息**：
  - 状态标签
  - 已采集数据条数
  - 已运行时间

### 4.2 右侧日志面板
- Text 组件显示日志
- 不同级别不同颜色（INFO/WARNING/ERROR/SUCCESS/SYSTEM）

## 五、实现步骤

### 步骤1：创建 Laser780_UIAuto 类（复用）
- 从 Laser780UIAuto.py 导入或内嵌 `Laser780_UIAuto` 类

### 步骤2：创建 PowerReader 类
- 基于 power.py 的实现创建 `PowerReader` 类
- 使用 pywinauto (uia backend) 连接功率计
- 实现数据读取方法

### 步骤3：创建 LaserMeterApp 主应用类
- 基于 APE_Pulse.py 的界面风格
- 实现完整的 tkinter UI

### 步骤4：实现数据采集逻辑
- 创建采集工作线程
- 同时调用两个读取器获取数据
- 按设定间隔同步采集
- 数据写入 CSV 文件

### 步骤5：添加状态更新和日志
- 实时更新状态信息
- 显示采集进度

### 步骤6：添加异常处理和资源清理
- 窗口关闭时正确停止采集
- 释放资源

## 六、CSV输出格式
列顺序：时间戳、电流1、电流2、温度、二极管1温度、Power1、Power2、Power、箱温度、光学功率

## 七、依赖项
- pywinauto
- tkinter (内置)
- PIL (用于图像处理)
- pytesseract (如需OCR)
- threading (内置)

## 八、注意事项
1. 两个数据源需要在不同线程读取，避免阻塞
2. 使用动态补偿睡眠时间确保精确间隔
3. UI更新需通过 `root.after()` 线程安全更新
4. 采集停止时正确设置事件标志
