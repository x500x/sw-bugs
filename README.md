# SW Bugs

记录自己实际遇到的 SolidWorks 相关 bug：现象、根因、解决办法。每条问题的完整分析放在对应子目录，这里做索引和摘要。

## Bug 索引

| # | 问题 | 影响版本 | 状态 |
|---|---|---|---|
| 1 | Explorer 浏览 SW 文件时崩溃 / CPU 自旋（`sldmfcu.dll` 属性处理器数据竞争） | SW 2020 / 2023 | 已有二进制补丁 |

---

## 1. Explorer 崩溃 / CPU 自旋 —— `sldmfcu.dll` 属性处理器竞态

**目录**：[`sldmfcu.dll/`](sldmfcu.dll/)　**详细文档**：[README_sldmfcu_race_bug.md](sldmfcu.dll/README_sldmfcu_race_bug.md)

### 现象

Windows 资源管理器在打开/浏览含 SolidWorks 文件（`.sldprt/.sldasm/.slddrw` 等）的文件夹时：

- `explorer.exe` 偶发崩溃（`0xC0000005` 访问冲突）；
- 或某个文件夹窗口进程**两个线程各占满一核、零磁盘 I/O 持续 Running**，整机 CPU 长期 20%~30%。

两种表现是同一个 bug 的不同结果（有时崩、有时死循环）。

### 根因

`sldmfcu.dll` 里的 `suXMLWrapper_c` 构造函数每次都会调用 `iInitializeInvalidXMLCharsMap`，该函数**无锁**地往进程级静态 `CMapStringToString` 插入 ~50 条转义映射。Explorer 属性系统用线程池并发调用属性处理器，多个线程同时改同一张 MFC `CMap` → 结构破坏 → 空指针崩溃或链表遍历死循环。

SW 2026 已修复（改成 `std::map` + 互斥锁 + 只初始化一次）；2020/2023 有该 bug。

### 解决方法

给 `sldmfcu.dll` 打二进制补丁，用进程内自旋锁把建表过程串行化：

```powershell
# 1) 备份
Copy-Item "<安装目录>\sldmfcu.dll" "<安装目录>\sldmfcu.dll.bak"
# 2) 替换为对应版本的补丁文件
Copy-Item "sldmfcu_v28_patched.dll" "<安装目录>\sldmfcu.dll" -Force   # SW2020
Copy-Item "sldmfcu_v31_patched.dll" "<安装目录>\sldmfcu.dll" -Force   # SW2023
# 3) 重启资源管理器
Stop-Process -Name explorer -Force
```

换新版本时可重新生成补丁：

```powershell
python sldmfcu.dll/swpatch_generic.py "<源sldmfcu.dll>" "<输出.dll>" 0x<init函数地址>
```

> 注意：修改后 Authenticode 签名失效；SW 升级/修复会覆盖补丁，需重新打；务必保留 `.bak`。

### 附带文件

| 文件 | 说明 |
|---|---|
| `sldmfcu2020sp0.0.dll` / `sldmfcu2023sp0.dll` / `sldmfcu2026sp0.dll` | 原版 DLL（v28 / v31 / v34） |
| `sldmfcu_v28_patched.dll` / `sldmfcu_v31_patched.dll` | 已打补丁的 DLL |
| `swpatch_generic.py` | 通用补丁器 |
| `swinfo.py` | 扫描函数调用点 / 节布局，换版本时定位用 |

---

## 新增一条 Bug

1. 在仓库根目录建一个以模块/文件命名的子目录（如 `xxx.dll/`）；
2. 子目录里放详细分析（现象 → 根因 → 修复 → 验证 → 注意事项）和补丁脚本/产物；
3. 在本文件「Bug 索引」表加一行，并补一节摘要（现象 / 根因 / 解决方法 / 文件清单）。
