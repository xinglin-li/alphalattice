# 数据与备份

可在此查看研究资料的保存位置，并了解如何备份、恢复和释放磁盘空间。

<a id="where-data-live"></a>

## 我的数据存放在哪里？ {#where-is-my-data-stored}

工作区文件夹保存自行编写的文件和研究输出。共享数据和研究结果保存在独立的数据文件夹。Windows 默认使用用户本地应用数据目录下的 AlphaLattice 文件夹。macOS 和 Linux 默认使用用户数据目录下的 alphalattice 文件夹。仅复制工作区会留下共享数据。

缓存可以重新生成。如需查看现有备份的位置，请在工作台的**设置**中打开**存储与备份**，在**备份**区域选择**复制路径**。请另存一份备份，以便在该磁盘发生故障时仍可访问。

<a id="prepare"></a>

<a id="updates-and-data-issues"></a>

<a id="how-current-is-my-data"></a>

## 怎样把行情更新到当日收盘？ {#how-do-i-refresh-price-data-to-todays-close}

如需把行情更新到当日收盘，请在数据源发布收盘价后运行[每日更新](../../positions/daily-update.md)。联网条件见[隐私](privacy.md#workspace-network-and-consent)。

在工作台打开**数据**，可查看数据覆盖的最后一个交易日、名单的覆盖情况，以及哪些公司未纳入本次更新。每日数据检查会列出最近一次更新或所选更新中的问题。

<a id="repair"></a>

### 为什么缺少某日的行情？ {#what-if-a-price-is-missing}

请在**数据**页打开相应问题，查看受影响的公司、可选处理方式及其影响，再作确认。如需重新考虑此前因行情问题暂停纳入的公司，可在同一页面重新打开对应问题。有关数据源访问条件，请参阅[第三方数据](https://alphalattice.dev/docs/zh/guide/handbook/third-party-and-data/)。

<a id="keep"></a>

<a id="backup-and-restore"></a>

## 如何备份工作区？ {#how-do-i-back-up-my-workspace}

将研究迁移到另一台计算机前，请先备份工作区。

1. 在工作台的**设置**中打开**存储与备份**，找到**备份**。
2. 选择**立即备份**并确认。备份保存在工作区文件夹之外。
3. 确认备份清单已显示本次备份，再使用该备份。

数据更新先返回结果，随后在 AlphaLattice 空闲时自动备份。

备份包含研究记录、工作区的行情以及备份中列明的策略和模型文件。部分表格或文件可能未纳入。请查看备份和恢复结果，确认保存范围以及需要重新准备的内容。备份应与工作区一并妥善保管。

<a id="restore"></a>

## 如何恢复工作区？ {#how-do-i-restore-my-work}

可将工作区恢复到新建或空白文件夹，原工作区可以保留。

1. 使用[备份清单命令](commands.md#backup-list)查找备份。如在其他文件夹或计算机上恢复，请使用清单中显示的完整备份编号。
2. 按照[恢复命令](commands.md#backup-restore)指定备份及目标文件夹。
3. 查看恢复结果，确认是否缺少文件或数据。打开恢复后的工作区，执行一次数据准备，再继续研究。

<a id="move"></a>

## 数据能否移到另一块磁盘，或在两台计算机上同时使用？ {#can-i-move-my-data-to-another-disk-or-use-two-computers}

请先停止 AlphaLattice，再移动数据文件夹。原位置已无法访问时，可通过[数据文件夹选项](commands.md#serve)指定新位置的绝对路径并打开工作区。原位置仍存在时，AlphaLattice 会拒绝改用其他数据文件夹。

同一工作区应在一台计算机上运行。需要在另一台计算机上继续研究时，请先备份，再在目标计算机上恢复。如需建立独立工作区，请恢复到另一个文件夹。直接复制工作区文件夹仍会指向原数据。

<a id="machine-data-roots-in-028"></a>

<a id="machine-data-root-backups"></a>

## 升级失败后，如何恢复先前的数据？ {#how-do-i-recover-after-an-upgrade-fails}

请重新启动同一版本：中断的升级会从停下的位置继续，尚未移动的内容保持原样。如果再次被拒绝，请按回答给出的步骤处理。[数据升级](upgrading.md)之前所做的备份会保留在本机。

<a id="storage"></a>

## 磁盘空间不足时，可以清理哪些内容？ {#what-can-i-clear-when-disk-space-is-low}

在工作台的**设置**中打开**存储与备份**，可查看工作区和共享数据占用的空间，以及磁盘剩余空间。

1. 选择**检查可清理空间**，查看拟移除的内容。
2. 核对无误后，再确认清理。

清理会保护当前使用的研究资料以及明确保留的结果。无工作区使用且未明确保留的结果，默认七天后可以清理。若要调整天数，请在启动 AlphaLattice 前将 `ALPHALATTICE_RETENTION_DAYS` 设为正整数。删除文件夹已无法访问的工作区需要单独确认。若文件夹所在磁盘尚未接入，请先连接该磁盘，再决定是否移除工作区。
