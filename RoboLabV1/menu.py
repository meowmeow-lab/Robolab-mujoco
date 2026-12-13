"""Windows 启动器。密钥只在当前进程内读取。"""
from pathlib import Path
import subprocess
import sys

root=Path(__file__).resolve().parent
options={
 "1":["lab.py","--inject","--open"],
 "2":["lab.py","--viewer","--open"],
 "3":["lab.py","--ark","--physics","--preview","--open"],
 "4":["lab.py","--ark","--viewer","--open"],
 "5":["lab.py","--ark","--viewer","--open","--inject"],
 "6":["test_lab.py","-v"],
 "7":["evaluate.py","--physics"],
 "8":["lab.py","--viewer","--open","--seed","1"],
}
while True:
    print("""
    RoboLab Agent    1.0   /   仅仿真
    默认题  避开红色，按近到远叠两块

    1  离线演练与超时恢复（合成数据）
    2  MuJoCo + 规则，场景 3
    3  方舟 + MuJoCo，仅预览计划
    4  方舟 + MuJoCo，执行任务
    5  方舟 + MuJoCo，注入一次下发前超时
    6  运行离线单元测试
    7  MuJoCo 规则验收，30 次，无 API 调用
    8  MuJoCo + 规则，场景 1
    0  退出
    选项 3、4、5 会调用方舟并可能产生费用。""")
    choice=input("请选择：").strip()
    if choice=="0":
        break
    if choice not in options:
        continue
    args=options[choice].copy()
    if choice in ("3","4","5"):
        command=input("请输入指令，回车用默认题：").strip()
        if command:
            args.append("--command="+command)
    subprocess.run([sys.executable,"-X","utf8",*args],cwd=root)
