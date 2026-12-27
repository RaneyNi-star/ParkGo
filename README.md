# ParkGo 智慧停车管理系统

基于 MySQL、Flask 和原生 JavaScript 的数据库课程设计项目，提供车主与管理员两个使用入口，覆盖车位预约、入场停车、离场结算和后台管理。

## 核心功能

- **车主端**：分区域、分楼层查看车位，绑定车辆，预约、取消预约、入场与离场结算。
- **管理端**：区域与车位管理、用户管理、预约及停车记录、营收统计、操作日志和数据库对象查看。
- **AI 助手**：接入 DeepSeek，提供停车业务问答及操作指引，支持本地应答。
- **数据保护**：密码加盐 SHA-256 哈希存储、敏感字段脱敏、角色授权、数据库备份与恢复。
- **并发控制**：事务、行锁、版本号乐观锁、死锁处理及隔离级别实验。

## 技术栈

MySQL 8.0+（InnoDB） · Python 3.12 · Flask · PyMySQL · HTML / CSS / JavaScript

## 系统预览

| 车主端 | 管理端 |
| --- | --- |
| ![车位总览](docs/screenshots/02_owner_spaces.png) | ![管理面板](docs/screenshots/12_admin_dashboard.png) |

以上为项目演示截图。

## 数据库设计

| 数据库对象 | 数量 |
| --- | ---: |
| 业务表 | 7 |
| 视图 | 7 |
| 存储过程 | 16 |
| 触发器 | 12 |
| 定时事件 | 1 |

数据库通过主外键、联合索引及约束保持数据一致性，使用存储过程和触发器实现车位状态流转、停车计费及操作审计，定时事件处理超时预约。

## 本地运行

安装 Python 及 MySQL，并确保 mysql 客户端可用。

```powershell
pip install -r requirements.txt
$env:PARKGO_ADMIN_PASSWORD = "你的 MySQL 管理员密码"
python server/init_db.py
python server/app.py
```

初始化会重建 parking_db，请在独立开发或演示环境执行。

访问 http://127.0.0.1:5000。AI 助手可选配置 DEEPSEEK_API_KEY 环境变量。本地配置和真实密钥请勿提交到仓库。

## 项目结构

| 目录 | 说明 |
| --- | --- |
| database/ | 建表、视图、存储过程、触发器、事件与授权脚本 |
| server/ | Flask 后端与数据库连接 |
| web/ | 前端页面、样式及交互 |
| backup/ | 数据库备份与恢复脚本 |
| tests/ | 接口、并发、权限与界面测试 |
| docs/ | 项目截图及演示说明 |

