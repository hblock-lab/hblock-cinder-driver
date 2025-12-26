# HBlock Cinder Driver
## 项目简介
HBlock Cinder Driver 是面向 OpenStack 块存储服务（Cinder）的官方对接插件。该驱动实现了与天翼云自主研发的[存储资源盘活系统HBlock](https://www.ctyun.cn/products/hblock)的无缝集成，使 OpenStack 能够将 HBlock 提供的分布式虚拟磁盘资源作为持久化块存储使用。  
HBlock 是一套轻量级、全用户态的软件定义存储系统，可将通用服务器中的闲置存储资源转化为高可用的分布式块存储，并通过标准 iSCSI 协议提供服务。通过部署本驱动，OpenStack Cinder 即可直接管理和分配 HBlock 的逻辑卷，为云主机实例提供高性能、可扩展且高可靠的块设备支持。  
该插件遵循 OpenStack 标准的驱动架构，实现了卷的创建、删除、挂载与卸载等全生命周期管理。借助 HBlock 良好的异构兼容性与集约化资源利用能力，本驱动有助于企业在 OpenStack 云环境中实现存储资源的统一调度与绿色增效，满足持续演进的 IT 架构需求。  

**官方文档**: [HBlock Cinder Driver 使用手册](https://www.ctyun.cn/document/10066310/10725143)

## 核心特性
- 📦 **全生命周期存储管理**：
  - **卷管理**：支持灵活创建、删除、扩展、挂载/卸载卷，满足多样化业务场景的存储需求。
  - **快照管理**：提供快照的创建、删除、回滚与克隆功能，保障数据安全与高效恢复。
  - **克隆操作**：通过快照或现有卷快速创建新卷，提升数据复制与测试效率。
- 📊 **智能存储监控与资源掌控**：
  - **存储池查询**：实时查看存储池的容量与使用情况，帮助用户掌握资源动态，优化存储分配。
- ⚙️ **性能与资源精细化控制**:
  - **QoS 策略**：支持自定义卷的 QoS 策略，精准控制 IOPS 和带宽，保障关键业务性能。 
  - **多副本与纠删码**：支持单副本、多副本及 EC 纠删码冗余模式，兼顾数据可靠性与存储效率。
- 🛡️ **高可用与容错保障**:
  - **高可用架构**：采用 Active-Standby 高可用模式，确保服务持续稳定运行，降低停机风险。 
  - **多路径 I/O（MPIO）**：集群版支持 MPIO 多路径 I/O，提升系统容错能力与性能稳定性。
- 🌐  **云平台深度集成**:
  - **Glance 集成**：支持将 HBlock 卷作为 Glance 镜像后端，实现镜像与存储的一体化管理。 
  - **Nova 集成**：虚拟机可直接使用 HBlock 卷作为系统盘或数据盘，提升虚拟化部署的灵活性与效率。

## 📚 文档导航
- [技术栈](#技术栈)
- [环境要求](#环境要求)
- [安装部署](#安装部署)
- [配置指南](#配置指南)
- [基本使用](#基本使用)
- [许可证信息](#许可证信息)
- [版本信息](#版本信息)
- [参与贡献](#参与贡献)
- [致谢](#致谢)

## 技术栈
Python 语言, 遵循 OpenStack 的 Cinder Driver 架构。

## 环境要求
| 组件 | 版本要求 |
|------|----------|
| OpenStack | Queens ~ Dalmatian |
| Python | 2.7+ |
| HBlock | 3.5.0+ |

## 安装部署

### 前置条件
Cinder、Glance、Nova 所在节点需要安装 iSCSI 工具及配置 MPIO:

- 安装 iSCSI 工具
```bash
# CentOS/RHEL
yum -y install iscsi-initiator-utils
# Ubuntu/Debian  
apt install open-iscsi
```
- 安装 Multipath
```bash
# CentOS/RHEL
yum -y install device-mapper-multipath device-mapper-multipath-libs
# Ubuntu/Debian
apt install multipath-tools
```
- 配置 Multipath
```bash
cp /usr/share/doc/device-mapper-multipath-*/multipath.conf /etc/multipath.conf
```
在/etc/multipath.conf中增加如下配置：
```bash
defaults {
  user_friendly_names yes
  find_multipaths yes
  uid_attribute "ID_WWN"
}
devices {
  device {
    vendor "CTYUN"
    product "iSCSI LUN Device"
    path_grouping_policy failover
    path_checker tur
    path_selector "round-robin 0"
    hardware_handler "1 alua"
    rr_weight priorities
    no_path_retry queue
    prio alua
  }
}
```
- 重启 multipathd 服务
```bash
# CentOS/RHEL
systemctl restart multipathd
systemctl enable multipathd
# Ubuntu/Debian
systemctl restart multipath-tools.service
systemctl enable multipath-tools.service
```

### 安装驱动
1. 生成驱动包
```bash
./package.sh 1.3.0
```
2. 选择安装方式  
    - 方式一：作为独立 Python 包安装
    ```bash
    python setup.py install --prefix=/usr
    ```
    路径说明：若 OpenStack 安装在 /usr/lib/python3.6/site-packages，则 --prefix 应指定为 Python 包根目录的上一级，即：/usr  
    - 方式二：复制到 Cinder 驱动目录
    ```bash
    cp -r stor_driver /usr/lib/python3.6/site-packages/cinder/volume/drivers/
    ```
    注意：需根据实际环境调整路径

3. 重启服务（两种方式均需执行）
```bash
systemctl restart openstack-cinder*
```

## 配置指南
### 配置卷类型
在 /etc/cinder/cinder.conf 中添加 HBlock 后端配置：
```bash
[DEFAULT]
enabled_backends = hblock-volume

[hblock-volume]
volume_driver = stor_driver.driver.driver_stor.StorDriver
volume_backend_name = hblock-volume
stor_provider = HBlock
stor_api_user = storuser
stor_api_password = your_password
stor_api_endpoint = https://hblock-ip:api-port
storage_mode = local
local_storage_class = EC 2+1
write_policy = WriteBack
sector_size = 4096
```
上述配置只列出了创建卷的部分参数，更详细的配置说明，可参考 [HBlock Cinder Driver 使用手册](https://www.ctyun.cn/document/10066310/10725143)

### 创建卷类型
```bash
cinder type-create hblock-volume
cinder type-key hblock-volume set volume_backend_name=hblock-volume
```

### 重启 Cinder 服务
```bash
systemctl restart openstack-cinder*
```

## 基本使用
### 创建卷
```bash
openstack volume create --size 100 --type hblock-volume my-volume
```
### 创建快照
```bash
openstack volume snapshot create --volume my-volume my-snapshot
```
### 通过快照方式创建新卷
```bash
openstack volume create --snapshot my-snapshot --size 100 cloned-volume-from-snapshot
```
### 通过卷方式创建新卷
```bash
openstack volume create --source my-volume --size 100 cloned-volume-from-volume
```

### 与 Nova 集成
1. 准备一个操作系统镜像（镜像已上传到glance中），以镜像为源创建卷
    ```bash
    openstack volume create --size 100 --image my-image --type hblock-volume my-volume-from-image
    ```
2. 从卷创建虚拟机实例
    ```bash
    openstack server create --flavor m1.small --nic net-id=net1 --volume my-volume-from-image my-instance
    ```
3. 给虚拟机实例挂载卷
    ```bash
    openstack server add volume my-instance my-volume 
    ```

### 与 Glance 集成
1. 配置 Glance 使用 HBlock 作为镜像存储后端，在 /etc/glance/glance-api.conf 中，配置如下：
```bash
[DEFAULT]
show_image_direct_url = True
enabled_backends="file:file,cinder-hblock:cinder"

[glance_store]
stores=file,cinder-hblock
default_backend=file

[cinder-hblock]
cinder_os_region_name=RegionOne
cinder_store_auth_address=http://10.179.32.198:5000/v3
cinder_store_user_name=cinder
cinder_store_password=nomoresecret
cinder_store_project_name=service
cinder_volume_type=hblock-volume
cinder_enforce_multipath=True
cinder_use_multipath=True
rootwrap_config = /etc/cinder/rootwrap.conf
```
2. 重启服务
```bash
systemctl restart openstack-glance*
systemctl restart openstack-cinder*
```
3. 创建镜像，保存在cinder-hblock
```bash
glance image-create --name my-image2 --visibility public --disk-format qcow2 --container-format bare --file cirros-0.3.4-x86_64-disk.img --store cinder-hblock
```
4. 以镜像为源创建卷
```bash
openstack volume create --size 10 --image my-image2 --type hblock-volume my-volume2-from-image2
```
5. 以hblock-volume卷为源，创建镜像
- OpenStack 命令行
```bash
openstack image create my-image3 --volume my-volume2-from-image2
```
- Cinder 命令行
```bash
cinder upload-to-image my-volume2-from-image2 my-image4 --disk-format qcow2
```

## 许可证信息
本项目采用 [Apache License 2.0](LICENSE) 开源许可证。

## 版本信息
HBlock Cinder Driver 与 HBlock 版本的适配关系说明请参见 [修订记录](https://www.ctyun.cn/document/10066310/10589848)。

## 参与贡献

我们欢迎并感谢所有形式的贡献！无论是代码改进、文档完善、问题反馈还是功能建议，都是对项目发展的宝贵支持。

### 代码贡献流程

1. **Fork项目**: 点击 GitHub 页面右上角的"Fork"按钮，将项目复制到您的账户下
2. **创建分支**: 在您的 Fork 仓库中创建新的功能分支
   ```bash
   git checkout -b feature/your-feature-name
   ```
3. **开发实现**: 编写代码并确保通过测试
4. **提交更改**: 使用规范的提交信息格式
   ```bash
   git commit -m "feat: 添加新功能描述"
   ```
5. **推送分支**: 将分支推送到您的 Fork 仓库
6. **创建 PR**: 在 GitHub 上向主仓库发起 Pull Request

### 问题报告与功能建议

如果您发现 Bug 或有功能改进建议，请通过以下方式提交：

- **Bug报告**: 提供详细的重现步骤、环境信息和错误日志
- **功能建议**: 描述需求场景、预期行为和可能的实现方案
- **文档改进**: 指出文档中的不准确或缺失内容

### 代码规范要求

- **代码风格**: 遵循 Cinder 规范，使用一致的命名规则和注释风格
- **提交信息**: 使用约定式提交格式（feat, fix, docs, style, refactor, test, chore）
- **测试覆盖**: 新增功能应包含相应的测试
- **文档更新**: 代码变更涉及接口或功能时，需同步更新相关文档

## 致谢

感谢所有为这个项目做出贡献的开发者。

---

> 💝 **由 HBlock Team 用心打造**