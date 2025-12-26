# !/usr/bin/env python
# coding=utf-8
#
#    Copyright (C) 2025 China Telecom Cloud Technology Co., Ltd.
#    All rights reserved.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

import re
from oslo_utils import units
from cinder import exception
import time
import hashlib
from oslo_log import log as logging
from cinder.volume import qos_specs
from ..management_api import api
from ..management_api.util import compare_versions

LOG = logging.getLogger(__name__)


def retry(func, stop_max_attempt_number=5, wait_fixed=3):
    def wrapper(*args, **kw):
        retry_num = 0
        while retry_num < stop_max_attempt_number:
            rs = None
            try:
                rs = func(*args, **kw)
                return rs
            except Exception:
                retry_num += 1
                time.sleep(wait_fixed)
                if retry_num == stop_max_attempt_number:
                    break

    return wrapper


def trace_run_time(func):
    """
    Decorator for counting function execution time.
    :param func: Original exec fuction
    :return: Original return value
    """

    def wrapper(*args, **kw):
        local_time = time.time()
        try:
            ret = func(*args, **kw)
            LOG.info(
                "STOR_LOG Show the run time of function [{}]: {:.2f}".format(
                    func.__name__, time.time() - local_time
                )
            )
            return ret
        except Exception:
            LOG.info(
                "STOR_LOG Show the run time of function exception [%s]: %.2f"
                % (func.__name__, time.time() - local_time)
            )
            raise

    return wrapper


def catch_exception(func):
    """
    Decorator for catch exception.
    :param func: Original exec fuction
    :return: Original return value
    """

    def wrapper(*args, **kw):
        try:
            return func(*args, **kw)
        except Exception as e:
            LOG.error(
                "STOR_LOG Get exception when wrapping function. e={e}".format(e=e)
            )

    return wrapper


class DriverUtil(object):
    """
    Driver util class.
    """

    METADATA_KEY_OF_LUN_NAME = "e3066840"
    METADATA_KEY_OF_TARGET_NAME = "31b694cd"

    TEMP_STOR_SNAPSHOT_NAME_PREFIX = "62c4d13e_"
    TEMP_STOR_BACKUP_SNAPSHOT_NAME_PREFIX = "dcef61f1_"

    HBLOCK_3_10_0 = "3.10.0alpha0"
    QOS_MIN_STOR_VERSION = HBLOCK_3_10_0
    TOTAL_QUOTA_MIN_STOR_VERSION = HBLOCK_3_10_0
    LUN_FILTER_POOL_VERSION = HBLOCK_3_10_0
    QOS_NAME_FORMAT = "CINDER-{lun}"

    LUN_STATUS_CHECK_INTERVAL = 10
    LUN_STATUS_CHECK_COUNT = 60

    QOS_KEY_LIST = [
        "total_iops_sec",
        "read_iops_sec",
        "write_iops_sec",
        "total_bytes_sec",
        "read_bytes_sec",
        "write_bytes_sec",
        "total_iops_sec_max",
        "read_iops_sec_max",
        "write_iops_sec_max",
        "total_bytes_sec_max",
        "read_bytes_sec_max",
        "write_bytes_sec_max",
    ]
    QOS_STOR_KEY_LIST = [
        "IOPS",
        "readIOPS",
        "writeIOPS",
        "Bps",
        "readBps",
        "writeBps",
        "IOPSBurst",
        "readIOPSBurst",
        "writeIOPSBurst",
        "BpsBurst",
        "readBpsBurst",
        "writeBpsBurst",
    ]

    @classmethod
    def translate_gb(cls, size):
        """
        translate kb to GB
        :rtype: long
        :param size: kb
        :return: Gb
        """
        gb = (size * units.Ki) / units.Gi
        if gb < 0 or gb > 1024 * 1024:
            msg = "Param invalid. Capacity must set int range [1G ~ 1P]"
            raise exception.InvalidParameterValue(msg)
        return gb

    @classmethod
    def check_lun_name(cls, name):
        """
        Check the validity of volume name.
        :param name: name to be checkd
        :return:
        """
        LOG.info("STOR_LOG Show volume:{name}".format(name=name))
        if re.match("^[a-z0-9.-]{1,16}$", name) is None:
            msg = "Param invalid. The volume name must be set to 1 to 16 characters. The name can only contain upper and lower case English letters and numbers."
            raise exception.InvalidParameterValue(msg)

    @classmethod
    def get_msg_from_exception(cls, msg, msg_now):
        """
        Get real exception message.
        :param msg: base exception msg
        :param msg_now: real exception msg
        :return:
        """
        if len(msg) < len(msg_now):
            pos = 0
            for v in msg_now:
                if msg[pos] != v:
                    return msg_now[pos:]
                pos += 1
        return None

    @classmethod
    def subnet_match(cls, subnet, ip):
        if subnet == "":
            return True
        net = IPNetwork(subnet)
        ip_list = list(net)
        ipaddr = IPAddress(ip)
        if ipaddr in ip_list:
            return True
        else:
            return False

    @classmethod
    def get_match_ip_addr(cls, conf, iSCSITarget):
        """
        Get external ip when user config external ip mapping, otherwise return Original ip.
        :param conf: driver config.
        :param iSCSITarget: iSCSITarget info.
        :return:
        """
        ret_ip = ""
        ret_port = 0
        is_find = False
        if "targetPortalIP" in iSCSITarget:
            if (
                "status" in iSCSITarget["targetPortalIP"]
                and iSCSITarget["targetPortalIP"]["status"] == "Enabled"
            ):
                for ipInfo in iSCSITarget["targetPortalIP"]["ips"]:
                    ret_ip = ipInfo["ip"]
                    ret_port = ipInfo["port"]
                    is_find = True
                    break
        if is_find == False:
            for ipInfo in iSCSITarget["ips"]:
                ret_ip = ipInfo["ip"]
                ret_port = ipInfo["port"]
                is_find = True
                break

        if is_find == False:
            msg = "STOR_LOG Query target ip failed. TargetAddress={tg}, iSCSITarget={iscsitg}".format(
                tg=conf.TargetAddress, iscsitg=iSCSITarget
            )
            raise exception.VolumeDriverException(msg)
        return "{ip}:{port}".format(ip=ret_ip, port=ret_port)

    @classmethod
    def get_stor_lun_name(cls, name):
        """
        Get stor name from openstack volume uuid.
        :param name: uuid
        :return: name , MD516
        """
        m = hashlib.md5()
        b = name.encode(encoding="utf-8")
        m.update(b)
        str_md5 = m.hexdigest()
        return str_md5[8:24]

    @classmethod
    def get_volume_metadata(cls, volume):
        ret = volume.get("metadata", {})
        LOG.info("metadata:{ret}".format(ret=ret))
        return ret

    @classmethod
    def get_target_name_and_lun_name(cls, volume):
        metadata = cls.get_volume_metadata(volume)
        volume_calcu_name = cls.get_stor_lun_name(volume["name"])
        if cls.METADATA_KEY_OF_LUN_NAME in metadata:
            lun_name = metadata[cls.METADATA_KEY_OF_LUN_NAME]
            LOG.info(
                "Got volume in metadata. The lun name is {lun_name}.".format(
                    lun_name=lun_name
                )
            )
        else:
            lun_name = volume_calcu_name
            LOG.info(
                "Got lun name {lun_name} from volume name {volume}".format(
                    lun_name=lun_name, volume=volume["name"]
                )
            )

        if cls.METADATA_KEY_OF_TARGET_NAME in metadata:
            target_name = metadata[cls.METADATA_KEY_OF_TARGET_NAME]
            LOG.info(
                "Got volume in metadata. The target name is {target_name}.".format(
                    target_name=target_name
                )
            )
        else:
            target_name = volume_calcu_name
            LOG.info(
                "Got target name {target_name} from volume name {volume}".format(
                    target_name=target_name, volume=volume["name"]
                )
            )

        return lun_name, target_name

    @classmethod
    def get_system_version(cls, lun_name, configuration):
        try:
            system_version_request = api.GetSystemVersion(configuration)
            system_version = system_version_request.do_request()
            if "version" in system_version and len(system_version["version"]) > 0:
                version = system_version["version"]
            if "type" in system_version and len(system_version["type"]) > 0:
                stor_type = system_version["type"]
            LOG.info(
                "STOR_LOG Get SystemVersion, version:{version}, stor_type:{stor_type}, lun_name:{lun}".format(
                    version=version, stor_type=stor_type, lun=lun_name
                )
            )
            return version, stor_type
        except Exception as e:
            LOG.warn(
                "STOR_LOG Get exception when get system version, err={err}, lun={lun}".format(
                    err=repr(e), lun=lun_name
                )
            )
            raise e

    @classmethod
    def get_system_info(cls, configuration):
        try:
            system_info_request = api.GetSystemInfo(configuration)
            system_info = system_info_request.do_request()
            if "storName" in system_info and len(system_info["storName"]) > 0:
                stor_name = system_info["storName"]
            if "storId" in system_info and len(system_info["storId"]) > 0:
                stor_id = system_info["storId"]
            LOG.info(
                "STOR_LOG Get SystemInfo, stor_name:{stor_name}, stor_id:{stor_id}".format(
                    stor_name=stor_name, stor_id=stor_id
                )
            )
            return stor_name, stor_id
        except Exception as e:
            LOG.warn(
                "STOR_LOG Get exception when get system info, err={err}".format(
                    err=repr(e)
                )
            )
            raise e

    @classmethod
    def is_integer_string_valid_and_greater_than(cls, str, low_limit):
        if str is not None and str != "":
            try:
                num = int(str)
                if num > low_limit:
                    return True
            except ValueError:
                pass
        return False

    @classmethod
    def traverse_snapshots(cls, lun_snapshots):
        snaps = []
        for snapshot in lun_snapshots:
            if "children" in snapshot and snapshot["children"]:
                snaps += cls.traverse_snapshots(snapshot["children"])
            snaps.append(snapshot)
        return snaps

    @classmethod
    def get_qos_stor_config_from_volume_type(
        cls, context, volume_type, stor_version, lun
    ):
        if not volume_type:
            return None

        qos_specs_id = volume_type.get("qos_specs_id")
        qos_specs_map = None
        if qos_specs_id is not None:
            ctxt = context.get_admin_context()
            vol_qos_specs = qos_specs.get_qos_specs(ctxt, qos_specs_id)
            LOG.info(
                "qos_specs: {vol_qos_specs}. qos_specs_id {qos_specs_id}".format(
                    vol_qos_specs=vol_qos_specs, qos_specs_id=qos_specs_id
                )
            )
            if vol_qos_specs["consumer"] in ("back-end", "both"):
                qos_specs_map = vol_qos_specs["specs"]
        if qos_specs_map is None:
            return None
        if compare_versions(stor_version, DriverUtil.QOS_MIN_STOR_VERSION) < 0:
            raise exception.VolumeDriverException(
                "QoS is not supported. Stor version is {stor_version}, but {min_version}+ is needed. {lun}".format(
                    stor_version=stor_version,
                    min_version=DriverUtil.QOS_MIN_STOR_VERSION,
                    lun=lun,
                )
            )
        storQosDict = {}
        if len(qos_specs_map.items()) == 0:
            storQosDict["IOPS"] = -1
            return storQosDict
        storQosDict["qosName"] = DriverUtil.QOS_NAME_FORMAT.format(lun=lun)
        for key, value in qos_specs_map.items():
            key = key.strip()
            value = value.strip()
            if not value:
                raise exception.VolumeDriverException(
                    "Empty QoS value, QoS key is {key}. {lun}".format(key=key, lun=lun)
                )
            try:
                qos_index = DriverUtil.QOS_KEY_LIST.index(key)
                storQosDict[DriverUtil.QOS_STOR_KEY_LIST[qos_index]] = value
            except Exception as e:
                LOG.warn(
                    "STOR_LOG Failed to get QoS {key} from list {list}, err={err}, lun={lun}".format(
                        err=repr(e), lun=lun, key=key, list=DriverUtil.QOS_KEY_LIST
                    )
                )
                raise exception.VolumeDriverException(
                    "Invalid QoS key {key}. {lun}".format(key=key, lun=lun)
                )

        return storQosDict

    @classmethod
    def wait_for_normal_and_active_lun(cls, lun_name, log_trace_id, configuration=None):
        retry_cnt = 0
        while True:
            request = api.QueryVolumeRequest(lun_name, configuration)
            lun_detail = request.do_request()
            if "Normal" == lun_detail["status"]:
                lun_has_active_target = False
                if 'iSCSITargets' in lun_detail and len(lun_detail['iSCSITargets']) > 0:
                    for target in lun_detail['iSCSITargets']:
                        if 'status' in target and target['status'] == "Active":
                            lun_has_active_target = True
                if lun_has_active_target:
                    LOG.info("STOR_LOG Suc to check effective lun {lun_name}, active iSCSI target exists."
                             " Retry cnt {retry_cnt}. {log_trace_id}".format(lun_name=lun_name, retry_cnt=retry_cnt,
                                                                             log_trace_id=log_trace_id))
                    return
                else:
                    LOG.info("STOR_LOG Failed to check effective lun {lun_name} for import. Active iSCSI target does"
                             " not exist. Retry cnt {retry_cnt}. {log_trace_id}".format(lun_name=lun_name,
                                                                                        retry_cnt=retry_cnt, log_trace_id=log_trace_id))
            else:
                LOG.info("STOR_LOG Failed to check effective lun {lun_name} for import. Status is '{status}'. "
                         "Retry cnt {retry_cnt}. {log_trace_id}".format(lun_name=lun_name, status= lun_detail["status"],
                                                                        retry_cnt=retry_cnt, log_trace_id=log_trace_id))
            retry_cnt += 1
            if retry_cnt > DriverUtil.LUN_STATUS_CHECK_COUNT:
                raise exception.VolumeDriverException(
                    "Failed to check effective LUN {lun_name}. {log_trace_id}"
                    .format(lun_name=lun_name, log_trace_id=log_trace_id))
            time.sleep(DriverUtil.LUN_STATUS_CHECK_INTERVAL)

class CacheManager(object):

    STOR_VERSION_MAP = {}
    STOR_TYPE_MAP = {}
    STOR_NAME_MAP = {}
    STOR_ID_MAP = {}

    @classmethod
    def set_cache(cls, configuration):
        volume_backend_name = configuration.volume_backend_name
        version, stor_type = DriverUtil.get_system_version("", configuration)
        CacheManager.STOR_VERSION_MAP[volume_backend_name] = version
        CacheManager.STOR_TYPE_MAP[volume_backend_name] = stor_type
        stor_name, stor_id = DriverUtil.get_system_info(configuration)
        CacheManager.STOR_NAME_MAP[volume_backend_name] = stor_name
        CacheManager.STOR_ID_MAP[volume_backend_name] = stor_id

    @classmethod
    def get_stor_version(cls, configuration):
        volume_backend_name = configuration.volume_backend_name
        return CacheManager.STOR_VERSION_MAP[volume_backend_name]

    @classmethod
    def get_stor_type(cls, configuration):
        volume_backend_name = configuration.volume_backend_name
        return CacheManager.STOR_TYPE_MAP[volume_backend_name]

    @classmethod
    def get_stor_name(cls, configuration):
        volume_backend_name = configuration.volume_backend_name
        return CacheManager.STOR_NAME_MAP[volume_backend_name]

    @classmethod
    def get_stor_id(cls, configuration):
        volume_backend_name = configuration.volume_backend_name
        return CacheManager.STOR_ID_MAP[volume_backend_name]
