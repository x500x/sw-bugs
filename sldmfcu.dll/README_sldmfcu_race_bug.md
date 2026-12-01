# SolidWorks `sldmfcu.dll` 属性处理器并发崩溃 / CPU 自旋 —— 根因与修复

> 适用版本：SOLIDWORKS 2020 (`sldmfcu.dll` 28.0.0.5028)、SOLIDWORKS 2023 (`sldmfcu.dll` 31.0.1.0004)
> 已修复版本：SOLIDWORKS 2026 (`sldmfcu.dll` 34.0.0.5070，`eDrawings 2026` 同代)

---

## 1. 现象（Symptom）

Windows 资源管理器（`explorer.exe`）出现两类异常，且高度关联 SolidWorks 文件：

- **崩溃**：打开/浏览含 SolidWorks 文件（`.sldprt/.sldasm/.slddrw/.sldlfp/.sldblk`）的文件夹时，`explorer.exe` 偶发崩溃（Application Error 1000，异常 `0xC0000005`）。
- **CPU 自旋**：某个独立的文件夹窗口进程（Windows 11 `SeparateProcess=1` 时每个文件夹窗口是独立 `explorer.exe`）**两个线程各占满一核、零磁盘 I/O、持续 Running**，表现为 `explorer.exe` CPU 长期 20%~30%（8 核机器上约 2 核）。

两者是**同一个 bug 的两种表现**（数据竞争：有时崩溃、有时死循环）。

---

## 2. 根因（Root Cause）

### 2.1 一句话

SolidWorks 的 shell 属性处理器在读取 SW 文档属性时，会构造 `suXMLWrapper_c` 对象；其构造函数**每次都无条件调用 `iInitializeInvalidXMLCharsMap`**，该函数**无任何锁**地往一个**进程级静态 `CMapStringToString`** 里插入「无效 XML 字符 → `_xNNNN_` 转义」映射表。当 Explorer 的属性系统在**多个线程池 worker 上并发构造** `suXMLWrapper_c` 时，两个线程同时向同一张 MFC `CMap` 插入 → **数据结构被破坏** → 空指针解引用（崩溃）或链表遍历死循环（CPU 自旋）。

### 2.2 调用链（来自崩溃转储的实证栈）

```
sldpropertyhandler.dll                        ← SolidWorks 属性处理器 (CSolidworkPropertyStore)
  └─ sldmfcu!suDocumentProperties::LoadFromStorage
       └─ sldmfcu!suXMLWrapper_c::suXMLWrapper_c          (构造函数)
            └─ sldmfcu!suXMLWrapper_c::iInitializeInvalidXMLCharsMap
                 └─ (MFC CMap 插入)
                      └─ mfc140u+0x23ef7d   mov rax,[rbx+0x10]  ← rbx=0，读 0x10 崩溃
```

- 崩溃转储：`C:\Users\<user>\AppData\Local\CrashDumps\explorer.exe.4976.dmp`
- 出错模块：`mfc140u.dll 14.44.35211.0`，偏移 `0x23ef7d`，异常 `0xC0000005`
- 故障指令：`mov rax, qword ptr [rbx+0x10]`，`rbx=0`（空指针）
- `rbx` 来自 `mov rbx,[rdi+0x20]`，`rdi` 即静态 map 对象；**map 内部链表头为空，代码却按非空去弹出节点**（并发修改导致的状态不一致）
- 线程起点：`ntdll!RtlQueueWorkItem` → Explorer 属性系统的**线程池 worker**（正是「多线程并发」的来源）

### 2.3 代码级细节（反汇编）

| | v28 (SW2020) | v31 (SW2023) |
|---|---|---|
| `iInitializeInvalidXMLCharsMap` | `0x3cac3710` | `0x3aa58830` |
| 静态 map `iInvalidXMLCharsMap` | `0x3cf0f320`（`CMapStringToString`） | `0x3af03870`（`CMapStringToString`） |
| 构造函数调用点（全部无条件调用） | `0x3cabf7c7` `0x3cabf8b7` `0x3cac456f` | `0x3aa543ce` `0x3aa544ae` `0x3aa59689` |
| 函数开头是否加锁 | 否（`sub rsp,28h` 后直接进入插入循环） | 否 |
| 是否「只初始化一次」 | 否（每次构造都重建） | 否 |

`iInitializeInvalidXMLCharsMap` 的实际形态（两版相同）：
```asm
sub rsp, 28h
lea r8, [rip+..]        ; value  "_xNNNN_"
lea rdx,[rip+..]        ; key    无效 XML 字符
lea rcx,[rip+..]        ; 同一个静态 CMapStringToString
call  <MFC CMap 插入>    ; ← 无锁，反复插入 ~50 条
... (重复 ~50 次) ...
ret
```

### 2.4 为什么是「并发」

Explorer 读取文件属性（详细信息列、预览、工具提示等）时，由 `windows.storage` 通过**线程池**并行调用已注册的属性处理器。同时浏览多个 SW 文件、或列表视图批量取属性时，会有多个 worker **同时**构造 `suXMLWrapper_c`、同时进入 `iInitializeInvalidXMLCharsMap` 改同一张静态表 → 数据竞争。

> 说明：触发**不是**某个特定文件或某个自动化工具造成的，而是「多个属性请求并发」。单线程读取（如脚本里 `GetDetailsOf` 单个调用）通常复现不了。

---

## 3. 后果（Consequence）

| 后果 | 表现 |
|---|---|
| **进程崩溃** | `explorer.exe` 访问冲突（`0xC0000005`）退出；若崩的是主 shell，桌面/任务栏会闪一下重启 |
| **CPU 自旋** | 独立文件夹窗口进程 2 个线程各 100%，整机约 2 核被占，风扇变响、掉电快、系统卡顿；**且零 I/O**，不是读盘慢 |
| **反复发生** | 只要还存在「并发读 SW 属性」，崩溃/自旋会重复出现（非一次性） |
| **影响范围** | 仅 Explorer 侧（属性显示/缩略图/右键上下文）。SW 本体、eDrawings 的运行不受影响 |

---

## 4. 版本差异

| 版本 | 静态 map 类型 | 每次构造重建 | 初始化加锁 | 结论 |
|---|---|---|---|---|
| v28 (SW2020) | `CMapStringToString` | 是 | **无** | ❌ 有竞态 bug |
| v31 (SW2023) | `CMapStringToString` | 是 | **无** | ❌ 有竞态 bug |
| v34 (SW2026) | `std::map<CString,…>` | 否（once guard） | **有**（`MSVCP140!_Mtx_lock/_Mtx_unlock`） | ✅ 已修复 |

即：**SW2026 已经修好了这个问题**（改成 `std::map` + 全局互斥锁 + 只初始化一次）。v28/v31 需要自行打补丁。

---

## 5. 修复方案（二进制补丁）

> 目标：不改 SW 版本、不卸载、不关属性处理器，直接给 `sldmfcu.dll` 打补丁，让建表串行化。

### 5.1 原理

用一个**进程内自旋锁**把 `iInitializeInvalidXMLCharsMap` 包起来：
- 同一时刻只允许一个线程执行建表；
- 其余线程自旋等待其完成；
- 建表是幂等的（表内容固定），串行化后不再出现并发结构性修改 → 崩溃/死循环消除。

### 5.2 补丁内容

1. **新增一个节 `.cave`**（属性 `可执行+可写`），放置桩代码 + 4 字节自旋锁：
```asm
sub rsp, 28h
xor eax, eax                       ; 自旋获取锁
mov edx, 1
lock cmpxchg dword [rip+LOCK], edx
jne  <acquire>                     ; 抢不到继续自旋
call <iInitializeInvalidXMLCharsMap>
mov dword [rip+LOCK], 0            ; 释放
add rsp, 28h
ret
```
2. **把该函数的所有直接调用点改指向桩**（v28/v31 各 3 处）。
3. 更新节表 `NumberOfSections`、`OptionalHeader.SizeOfImage`。

补丁位置：

| | 桩(.cave) VA | 锁变量 | 被改写的调用点 |
|---|---|---|---|
| v28 | `0x3cfa7000` | `0x3cfa702c` | 3 处 |
| v31 | `0x3afc2000` | `0x3afc202c` | 3 处 |

### 5.3 产物文件（本目录）

| 文件 | 说明 |
|---|---|
| `sldmfcu_v28_patched.dll` | v28（SW2020）已打补丁 |
| `sldmfcu_v31_patched.dll` | v31（SW2023）已打补丁 |
| `swpatch_generic.py` | 通用补丁器：`python swpatch_generic.py <源DLL> <目标DLL> <init函数地址>` |
| `swinfo.py` | 给定函数地址，扫描调用点 / 节布局（换新版本时用） |

### 5.4 应用步骤（管理员）

```powershell
# 1) 备份原文件（路径以你的实际安装目录为准）
Copy-Item "<安装目录>\sldmfcu.dll" "<安装目录>\sldmfcu.dll.bak"
# 2) 关闭 SolidWorks / 资源管理器后替换
Copy-Item "X:\c project\sldmfcu_v28_patched.dll" "<安装目录>\sldmfcu.dll" -Force
# 3) 重启资源管理器
Stop-Process -Name explorer -Force
```
v31 同理，替换到 SW2023 的安装目录。替换前核对版本：v28 应为 `28.0.0.5028`，v31 应为 `31.0.1.0004`。

### 5.5 换新版本时如何打

```powershell
# a) 先定位该版本 iInitializeInvalidXMLCharsMap 的地址（用导出符号或转储分析）
# b) 生成补丁
python swpatch_generic.py "<源sldmfcu.dll>" "<输出.dll>" 0x<函数地址>
```
脚本会自动扫描所有 `e8` 调用点、自动放置 `.cave` 节与自旋锁。

---

## 6. 已做的验证

- 调用点：均为**指令对齐的真实 `call`**，无 `jmp` 尾调用、无绝对地址/间接调用可绕过；
- 补丁 PE：节头对齐、文件偏移对齐、`ptr+size ≤ 文件大小`、`SizeOfImage` 覆盖、objdump 可正常解析；
- 桩代码：锁地址、`jne` 自旋点、`call` 目标全部正确；
- 通用脚本对 v28 重打结果与既有补丁 **SHA256 完全一致**；
- 新节头写入位置原本为全 0（未覆盖调试目录等）。

---

## 7. 注意事项 / 局限

1. **数字签名失效**：原 DLL 带 Authenticode 签名，修改后签名不再有效。普通 DLL 被 explorer 加载不校验签名，但「智能应用控制 / WDAC / 严格签名策略」或部分杀软可能拦截或误报。
2. **未做运行时实测**：以上为结构级验证；请在目标机替换后观察确认。
3. **异常展开盲点**：新增 `.cave` 无 `.pdata` 展开信息。若被包裹函数内部抛异常并向上展开经过该桩，展开可能出错；该函数仅插入固定表项，概率极低。
4. **升级/修复会覆盖补丁**：任何 SOLIDWORKS 修复或升级都会还原 `sldmfcu.dll`，需重新打。
5. **补丁仅针对「并发建表」这一处竞态**；若另有其它高 CPU 来源需单独排查。
6. **务必保留 `.bak`**，异常时还原。

---

## 8. 附：本次诊断方法（可复用）

1. `Get-Process`/性能计数器定位高 CPU 的 explorer 进程与热点线程（纯 CPU、零 I/O → 自旋）。
2. 从 `CrashDumps` 取 `explorer.exe.<pid>.dmp`，用 `cdb.exe` 分析：
   - `.ecxr` 取异常上下文；`k` 看栈；`u` 反汇编故障指令；
   - SW DLL 导出了 C++ 符号，可直接按名解析 `sldmfcu!suXMLWrapper_c::…`。
3. 用 `dumpbin`/`objdump`/自写 Python(capstone) 对比不同版本 DLL 中同一函数的实现（是否加锁 / 是否 once / 数据结构）。
4. 结论：v28/v31 无锁并发写静态 `CMapStringToString` → 竞态；v34 已用 `std::map + _Mtx_lock` 修复。
