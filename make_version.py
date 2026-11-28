"""依 core.VERSION 產生 PyInstaller 用的 Windows 版本資訊檔 version_info.txt（build.ps1 呼叫）"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "core.py"), encoding="utf-8").read()
ver = re.search(r'^VERSION = "([\d.]+)"', src, re.M).group(1)
nums = (ver.split(".") + ["0"] * 4)[:4]
tup = ", ".join(nums)

info = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tup}), prodvers=({tup}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040404B0', [
      StringStruct('CompanyName', ''),
      StringStruct('FileDescription', '看盤視窗 - 富邦新一代 API'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('InternalName', '看盤視窗'),
      StringStruct('OriginalFilename', '看盤視窗.exe'),
      StringStruct('ProductName', '看盤視窗'),
      StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [0x0404, 1200])])
  ]
)
"""
with open(os.path.join(HERE, "version_info.txt"), "w", encoding="utf-8") as f:
    f.write(info)
print("version", ver)
