import time
from pywinauto.application import Application
from pywinauto import timings

timings.Timings.window_find_timeout = 0
timings.Timings.exists_timeout = 0
timings.Timings.after_click_wait = 0

app = Application(backend="uia").connect(path=r"D:\Program Files (x86)\LBTEK\OpticalPowerMeter\OpticalPowerMeter.exe")
main_dlg = app.top_window()

table_id = "MainWidget.stackedWidget.pageMeasure.wgData.wgPowerTable.tableWidgetPower"
table_control = main_dlg.child_window(auto_id=table_id).wrapper_object()

def read_power_data():
    children = table_control.children()
    devices = []
    i = 4
    while i + 2 < len(children):
        dev = children[i].window_text()
        val = children[i + 1].window_text()
        unit = children[i + 2].window_text()
        if dev and val:
            devices.append((dev, val, unit))
        i += 3
    return devices

print("开始高速读取...")

while True:
    try:
        devices = read_power_data()
        for dev, val, unit in devices:
            print(f"{dev} {val} {unit}")

        time.sleep(1)

    except Exception as e:
        print(f"读取中断: {e}")
        break