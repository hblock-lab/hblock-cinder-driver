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
from oslo_config import cfg
from cinder import exception
from oslo_log import log as logging

LOG = logging.getLogger(__name__)


class StorConf(object):
    """
    stor config class.
    """

    @classmethod
    def check_str_value(cls, conf, key, scop=None, regex=None):
        """
        check the validity of the str.
        :param conf: driver config.
        :param key: the key to be checked
        :param scop: range of the value must in
        :param regex: regex of the value must matching
        :return:
        """
        value = getattr(conf, key)
        if value == "" or value is None:
            msg = "Config invalid, key:{key} must set!".format(key=key)
            raise exception.InvalidConfigurationValue(msg)

        if scop is not None and value not in scop:
            msg = (
                "Config invalid. key:{key} value:{v} must set in range:{range}!".format(
                    key=key, v=value, range=scop
                )
            )
            raise exception.InvalidConfigurationValue(msg)

        if regex is not None and re.match(regex, value) is None:
            msg = "Config invalid, key:{key} value={v} must set match regex:{regex}:{range}!".format(
                key=key, v=value, range=scop, regex=regex
            )
            raise exception.InvalidConfigurationValue(msg)

    @classmethod
    def check_str_nullable_value(cls, conf, key, scop=None, regex=None):
        """
        check the validity of the str.
        :param conf: driver config.
        :param key: the key to be checked
        :param scop: range of the value must in
        :param regex: regex of the value must matching
        :return:
        """
        value = getattr(conf, key)
        if value is None or len(value) <= 0:
            return

        if scop is not None and value not in scop:
            msg = (
                "Config invalid. key:{key} value:{v} must set in range:{range}!".format(
                    key=key, v=value, range=scop
                )
            )
            raise exception.InvalidConfigurationValue(msg)

        if regex is not None and re.match(regex, value) is None:
            msg = "Config invalid, key:{key} value={v} must set match regex:{regex}:{range}!".format(
                key=key, v=value, range=scop, regex=regex
            )
            raise exception.InvalidConfigurationValue(msg)

    @classmethod
    def check_str_nullable_with_integer_limits(
        cls, conf, key, integer_min=None, integer_max=None
    ):
        value = getattr(conf, key)
        if value is None or len(value) <= 0:
            return
        if value.isdigit():
            num = int(value)
            if integer_min is not None and num < integer_min:
                msg = "Config invalid, key:{key} value={v} must be greater than or equal to {integer_min}!".format(
                    key=key, v=value, integer_min=integer_min
                )
                raise exception.InvalidConfigurationValue(msg)
            if integer_max is not None and num > integer_max:
                msg = "Config invalid, key:{key} value={v} must be less than or equal to {integer_max}!".format(
                    key=key, v=value, integer_max=integer_max
                )
                raise exception.InvalidConfigurationValue(msg)
            return
        msg = "Config invalid, key:{key} value={v} must be integer!".format(
            key=key, v=value
        )
        raise exception.InvalidConfigurationValue(msg)

    @classmethod
    def check_conf(cls, conf):
        """
        Check the validity of the stor config.
        :param conf: driver config to be checked
        :return:
        """
        STOR_MSG_FORMAT = "STOR_LOG {msg}"
        try:
            # check stor_api_endpoint
            if len(conf.stor_api_endpoint) == 0:
                msg = "Config invalid, stor_api_endpoint set at least one!"
                raise exception.InvalidConfigurationValue(msg)
            msg = "Show config info. stor_api_endpoint:{v}".format(
                v=conf.stor_api_endpoint
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            index = 0
            for endpoint in conf.stor_api_endpoint:
                index += 1
                # need regx check url valid
                msg = "Show api endpoint list. {index} : {endpoint}".format(
                    index=index, endpoint=endpoint
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            # check stor_api_user
            cls.check_str_value(conf, "stor_api_user")
            msg = "Show config info. stor_api_user={v}".format(v=conf.stor_api_user)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            # check stor_api_password
            cls.check_str_value(conf, "stor_api_password")

            # check storage_mode
            cls.check_str_value(conf, "storage_mode", ["Local", "Cache", "Storage"])

            cls.check_str_nullable_with_integer_limits(
                conf, "redundancy_overlap", 1, 128
            )

            if bool(conf.stor_chap_user) != bool(conf.stor_chap_password):
                raise exception.InvalidConfigurationValue(
                    "The CHAP user and CHAP password must coexist."
                )

            cls.check_str_nullable_with_integer_limits(conf, "max_sessions", 1)

            cls.check_str_nullable_with_integer_limits(conf, "max_clone_depth", 0, 15)

            cls.check_str_nullable_value(
                conf, "flatten_volume_from_snapshot", ["true", "false", "True", "False"]
            )

            msg = "Show config info. storage_mode={v}".format(v=conf.storage_mode)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. stor_chap_user={v}".format(v=conf.stor_chap_user)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. url_scan_interval={v}".format(
                v=conf.url_scan_interval
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. local_storage_class={v}".format(
                v=conf.local_storage_class
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. high_availability={v}".format(
                v=conf.high_availability
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. write_policy={v}".format(v=conf.write_policy)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. stor_provider={v}".format(v=conf.stor_provider)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. min_replica={v}".format(v=conf.min_replica)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. max_sessions={v}".format(v=conf.max_sessions)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. pool={v}".format(v=conf.pool)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. cache_pool={v}".format(v=conf.cache_pool)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. sector_size={v}".format(v=conf.sector_size)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. ec_fragment_size={v}".format(
                v=conf.ec_fragment_size
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. server_numbers={v}".format(v=conf.server_numbers)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. stor_path={v}".format(v=conf.stor_path)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. group_size={v}".format(v=conf.group_size)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. manifest_ec_enabled={v}".format(
                v=conf.manifest_ec_enabled
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. manifest_ec_cell_size={v}".format(
                v=conf.manifest_ec_cell_size
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. redundancy_overlap={v}".format(
                v=conf.redundancy_overlap
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            if conf.storage_mode != "Local":
                msg = "Show config info. cloud_bucket_name={v}".format(
                    v=conf.cloud_bucket_name
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_prefix={v}".format(v=conf.cloud_prefix)
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_access_key={v}".format(
                    v=conf.cloud_access_key
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_endpoint={v}".format(
                    v=conf.cloud_endpoint
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_object_size={v}".format(
                    v=conf.cloud_object_size
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_storage_class={v}".format(
                    v=conf.cloud_storage_class
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_compression={v}".format(
                    v=conf.cloud_compression
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_sign_version={v}".format(
                    v=conf.cloud_sign_version
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_region={v}".format(v=conf.cloud_region)
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. cloud_index_range={v}".format(
                    v=conf.cloud_index_range
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                msg = "Show config info. delete_cloud_data={v}".format(
                    v=conf.delete_cloud_data
                )
                LOG.info(STOR_MSG_FORMAT.format(msg=msg))

                cls.check_str_value(conf, "cloud_bucket_name")

                cls.check_str_value(conf, "cloud_access_key")

                cls.check_str_value(conf, "cloud_secret_key")

                cls.check_str_value(conf, "cloud_endpoint")

                cls.check_str_nullable_value(
                    conf,
                    "cloud_object_size",
                    ["128", "256", "512", "1024", "2048", "4096", "8192"],
                )

                cls.check_str_nullable_value(
                    conf, "delete_cloud_data", ["true", "false", "True", "False"]
                )

                cls.check_str_nullable_value(conf, "cloud_sign_version", ["v2", "v4"])

                cls.check_str_nullable_value(
                    conf, "cloud_storage_class", ["STANDARD", "STANDARD_IA"]
                )

                cls.check_str_nullable_value(
                    conf, "cloud_compression", ["Enabled", "Disabled"]
                )

            msg = "Show config info. flatten_volume_from_snapshot={v}".format(
                v=conf.flatten_volume_from_snapshot
            )
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))

            msg = "Show config info. max_clone_depth={v}".format(v=conf.max_clone_depth)
            LOG.info(STOR_MSG_FORMAT.format(msg=msg))
        except exception.InvalidConfigurationValue:
            raise
        except Exception as e:
            raise exception.InvalidConfigurationValue(e.message)

    stor_opts = [
        cfg.ListOpt("stor_api_endpoint", default=[], help=""),
        cfg.StrOpt("stor_api_user", default="storuser", help=""),
        cfg.StrOpt("stor_api_password", default="", help=""),
        cfg.IntOpt("url_scan_interval", default=10, help=""),
        cfg.StrOpt("stor_provider", default="", help=""),
        cfg.StrOpt(
            "storage_mode",
            default="Local",
            help="storage mode, enum value set: ['Cache', 'Storage', 'Local'(default)]",
        ),
        cfg.StrOpt(
            "stor_chap_user",
            default="",
            help="CHAP name, can contain letters, digits, dots(.), colons(:), underscores(_) or hyphens(-), and the length is between 3 and 64",
        ),
        cfg.StrOpt(
            "stor_chap_password",
            default="",
            help="CHAP password, 12 to 16 characters and must contain at least 2 of the following: uppercase letters, lowercase letters, digits, underscores(_).",
        ),
        cfg.StrOpt(
            "local_storage_class",
            default="",
            help="storage class, enum value set: ['single-copy', '2-copy', '3-copy', 'EC 2+1'(default), 'EC N+M']\n"
            + "N and M are positive integers, N > M and N + M <= 128\n"
            "The data availability will be degraded when the number of available fault domains is less than N+M. Please add or repair fault domains as soon as possible.",
        ),
        cfg.StrOpt(
            "high_availability",
            default="",
            help="cluster mode can set whether to enable high availability, enum value set: ['ActiveStandby(as)'(default), 'Disabled(off)']",
        ),
        cfg.StrOpt(
            "write_policy",
            default="",
            help="write policy, enum value set: ['WriteBack(wb)'(default), 'WriteThrough(wt)', 'WriteAround(wa)']",
        ),
        cfg.IntOpt(
            "sector_size",
            default=-1,
            help="sector size in bytes, enum value set: [512, 4096(default)]",
        ),
        cfg.IntOpt(
            "ec_fragment_size",
            default=-1,
            help="EC fragment size in KiB, enum value set: [1, 2, 4, 8, 16(default), 32, 64, 128, 256, 512, 1024, 2048, 4096]",
        ),
        cfg.IntOpt(
            "server_numbers",
            default=-1,
            help="The number of servers where the Target will be created",
        ),
        cfg.ListOpt(
            "fault_domains",
            default=[],
            help="The iqns of a volume can be distributed across different fault domains.",
        ),
        cfg.StrOpt(
            "stor_path",
            default="",
            help="path to store data, only supported by standalone mode\nif not specified, HBlock will use the default path to store data",
        ),
        cfg.IntOpt(
            "min_replica",
            default=-1,
            help="minimum replica number, positive integer, default value is 1 for replica mode and N for EC N+M mode, value range is [1, copy number] for replica mode and [N, N+M] for EC N+M mode.",
        ),
        cfg.StrOpt(
            "max_sessions",
            default="",
            help="the maximum number of sessions allowed to be established by the iSCSI Target, valid value from 0 to 1024, the default value is 1",
        ),
        cfg.IntOpt("group_size", default=-1, help=""),
        cfg.BoolOpt("manifest_ec_enabled", help=""),
        cfg.IntOpt("manifest_ec_cell_size", default=-1, help=""),
        cfg.StrOpt(
            "pool",
            default="",
            help="storage pool, used to store the data of LUN, use the base pool by default\ncan not use the same pool for cache storage pool and storage pool",
        ),
        cfg.StrOpt(
            "cache_pool",
            default="",
            help="cache storage pool, used to store the cached data of LUN\ncan not use the same pool for cache storage pool and storage pool",
        ),
        cfg.StrOpt(
            "redundancy_overlap",
            default="",
            help="the number of copies/fragments from one data which are allowed to be distributed in the same fault domain. Different copies/fragments of the same data are distributed in different fault domains generally. When the fault domain is damaged, it is allowed to place multiple copies/fragments in the same fault domain according to the redundancy overlap principle",
        ),
        cfg.StrOpt(
            "cloud_bucket_name", default="", help="bucket name of object storage"
        ),
        cfg.StrOpt("cloud_access_key", default="", help="access key of object storage"),
        cfg.StrOpt("cloud_secret_key", default="", help="secret key of object storage"),
        cfg.StrOpt(
            "cloud_endpoint",
            default="",
            help="endpoint of object storage, use https protocol by default",
        ),
        cfg.StrOpt(
            "cloud_prefix",
            default="",
            help="the prefix for the LUN in the object storage",
        ),
        cfg.StrOpt(
            "cloud_object_size",
            default="",
            help="object size in KiB, enum value set: [128, 256, 512, 1024(default), 2048, 4096, 8192]",
        ),
        cfg.StrOpt(
            "cloud_storage_class",
            default="",
            help="storage class of object storage, enum value set: ['STANDARD'(default), 'STANDARD_IA']",
        ),
        cfg.StrOpt(
            "cloud_compression",
            default="",
            help="Compress the data uploaded to object storage, enum value set: ['Enabled(on)'(default), 'Disabled(off)']",
        ),
        cfg.StrOpt(
            "cloud_sign_version",
            default="",
            help="signature version to authenticate request, enum value set: ['v2'(default), 'v4']",
        ),
        cfg.StrOpt("cloud_region", default="", help="the region of endpoint"),
        cfg.StrOpt("cloud_index_range", default="", help=""),
        cfg.StrOpt(
            "delete_cloud_data", default="", help="delete all data in the cloud"
        ),
        cfg.StrOpt(
            "flatten_volume_from_snapshot",
            default="false",
            help="Whether to flatten volumes created from snapshots to remove dependency from volume"
            " to snapshot ",
        ),
        cfg.StrOpt(
            "max_clone_depth",
            default="5",
            help="Maximum depth of clone volume. A flattening operation is triggered on the clone volume "
            "when the clone depth of the source volume reaches this value. Set to 0 to disable cloning. "
            "Note: Lowering the value will not affect existing volumes whose clone depth exceeds the new threshold.",
        ),
        cfg.StrOpt(
            "enable_report_stor_capabilities_detail",
            default="true",
            help="Is detailed resource usage reported through the stats system",
        ),
    ]


CONF = cfg.CONF
CONF.register_opts(StorConf.stor_opts)
