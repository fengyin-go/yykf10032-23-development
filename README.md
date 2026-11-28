# 设备运维协作台

巡检员、设备主管和维修班组协同制定巡检计划、记录巡检结果、上报设备故障并跟踪维修进度。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 设备台账 | `equipment` | 设备 | 设备编号、设备名称、规格型号 |
| 巡检计划 | `patrol_plan` | 计划单 | 巡检区域、巡检周期、负责班组 |
| 巡检任务 | `patrol_task` | 任务单 | 关联计划、巡检设备、任务日期 |
| 巡检记录 | `check_result` | 巡检记录 | 关联任务、巡检项目、检查结果 |
| 故障上报 | `fault_report` | 故障单 | 故障设备、故障现象、发现时间 |
| 维修派单 | `repair_order` | 维修单 | 关联故障、维修班组、维修人员 |
| 配件管理 | `spare_part` | 配件 | 配件编号、配件名称、适用设备 |
| 巡检路线 | `patrol_route` | 路线 | 路线名称、覆盖区域、巡检点位 |
| 仪表抄录 | `meter_reading` | 抄表单 | 仪表编号、安装位置、上次读数 |
| 设备校准 | `calibration` | 校准单 | 设备编号、校准项目、标准值 |
| 安全检查 | `safety_check` | 检查单 | 检查区域、检查项目、检查结果 |
| 能耗分析 | `energy_usage` | 能耗记录 | 设备编号、用电度数、用气立方 |
| 加班管理 | `overtime_work` | 加班单 | 申请人、加班事由、加班日期 |
| 工具借用 | `tools_borrow` | 借用单 | 工具名称、工具编号、借用人员 |
| 外委修理 | `external_repair` | 委外单 | 委外设备、故障描述、委外厂商 |
| 巡检标准 | `check_standard` | 标准单 | 标准名称、适用设备、检查项目 |
| 值班日志 | `patrol_log` | 日志 | 值班日期、值班人员、本班事项 |
| 人员培训 | `training` | 培训记录 | 培训主题、培训对象、培训日期 |
| 设备调拨 | `equip_transfer` | 调拨单 | 设备编号、调出部门、调入部门 |
| 保养记录 | `maintain_record` | 保养单 | 设备编号、保养类型、保养内容 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块在 `backend/app/services/<模块>.py` 中维护领域逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 巡检现场资料证据保全

巡检记录（`check_result`）在普通登记之外，提供一条面向现场班组的保全提交链路，
解决「掉线重发重复成单、审核人拿不到原始证据、重启后资料丢失」的问题。

### 业务规则

- **幂等保全**：现场资料按「关联任务 + 巡检设备」生成稳定幂等键与任务提交编号
  （`TJSB-xxxx`）。班组掉线后重发同一份数据，只返回原证据回执并累计提交次数，
  不会产生第二条待审核巡检记录，主管不会多领到一份审核。
- **同笔快照哈希**：压力读数与渗漏描述等核心现场字段一起计算 SHA-256 快照哈希，
  写入证据回执（`提交编号#哈希前8位`）。审核时两道核验：记录指纹须与证据库一致、
  按当前值重算的哈希须与保全指纹一致，任何篡改都会被拦下。
- **完整资料才可签认**：压力读数与渗漏描述缺一不可。资料不完整时「审核结果」
  动作直接拒绝；班组凭原任务+设备补发即可补齐到同一笔证据，无需新建记录。
- **持久化与重启对账**：证据以 JSON 原子写落盘到 `backend/data/evidence.json`
  （可用环境变量 `EVIDENCE_DATA_DIR` 覆盖目录）。后端重启时自动对账重建巡检记录，
  审核处置状态（待审核/审核通过/已整改）与原读数一并恢复，不会回退或重复。
- **整修可追溯**：发起整修前必须先审核通过；整修后被确认过的原读数与异常描述
  随证据回执保留，班组刷新任务仍能核对同一组实测值。

### 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/evidence/check-result/submit` | 班组提交/补发现场资料，幂等保全并回写巡检记录 |
| GET | `/api/evidence/submission/{提交编号}` | 按任务提交编号找回原证据（重启后同样可查） |
| GET | `/api/evidence` | 列出全部证据回执，供审核逐条核验 |

巡检记录的动作接口（`/api/check_result/{id}/actions`）在「审核结果」前强制执行
回执核验；未走保全流程的历史记录仍沿用原动作链路。
