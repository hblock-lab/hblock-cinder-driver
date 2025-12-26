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

import json
from cinder import exception
from .util import compare_versions


class APIModel(object):
    """
    API request body model class.
    """

    @classmethod
    def build_create_target_request_body(cls, conf, target_name, server_ids):
        """
        Build body for create target request.
        :param conf: driver config
        :param target_name: name of target
        :return: body. type: json string
        """
        need_create_by_api = False
        body = {"targetName": target_name}
        if hasattr(conf, "server_numbers") and conf.server_numbers != -1:
            body["serverNumbers"] = conf.server_numbers
            if conf.server_numbers > 2:
                need_create_by_api = True
        if hasattr(conf, "max_sessions") and len(conf.max_sessions) > 0:
            body["maxSessions"] = conf.max_sessions
            if int(conf.max_sessions) > 1:
                need_create_by_api = True
        if hasattr(conf, "stor_chap_user") and conf.stor_chap_user != "":
            body["chap"] = {
                "name": conf.stor_chap_user,
                "password": conf.stor_chap_password,
                "status": "Enabled",
            }
            need_create_by_api = True
        if len(server_ids) > 0:
            body["server"] = server_ids
            need_create_by_api = True
        body["reclaimPolicy"] = "Delete"
        return json.dumps(body), need_create_by_api

    @classmethod
    def build_set_target_request_body(cls, conf):
        """
        Build body for set target request.
        :param conf: driver config
        :return: bdoy. type: json string
        """
        body = {
            "chap": {
                "name": conf.stor_chap_user,
                "password": conf.stor_chap_password,
                "status": "Enabled",
            }
        }
        return json.dumps(body)

    @classmethod
    def build_expand_volume_request_body(cls, capacity):
        """
        Build body for expand volume request.
        :return: bdoy. type: json string
        """
        body = {"capacity": capacity}
        return json.dumps(body)

    @classmethod
    def build_create_volume_request_body(
        cls,
        conf,
        target_name,
        lun_name,
        capacity,
        server_ids,
        version,
        type,
        qos_config,
    ):
        """
        Build body for create volume request.
        :param conf: driver config
        :param target_name: name of target
        :param lun_name: name of lun
        :param capacity: capacity of volume
        :param server_ids: server ids to set affinity
        :param version: system version
        :param type: system type
        :return: body. type: json string
        """
        return json.dumps(
            cls._build_create_request_body(
                lun_name,
                target_name,
                capacity,
                server_ids,
                version,
                type,
                qos_config,
                conf,
            )
        )

    @classmethod
    def build_clone_volume_request_body(
        cls,
        conf,
        target_name,
        lun_name,
        capacity,
        snapshot_name,
        server_ids,
        version,
        type,
        qos_config,
    ):
        """
        Build body for create volume request.
        :param conf: driver config
        :param target_name: name of target
        :param lun_name: name of lun
        :param capacity: capacity of volume
        :param snapshot_name: name of snapshot
        :param server_ids: server ids to set affinity
        :param version: system version
        :param type: system type
        :return: body. type: json string
        """
        d = cls._build_create_request_body(
            lun_name, target_name, capacity, server_ids, version, type, qos_config, conf
        )
        if len(snapshot_name) != 0:
            d["snapshotName"] = snapshot_name
        return json.dumps(d)

    @classmethod
    def _build_create_request_body(
        cls,
        lun_name,
        target_name,
        capacity,
        server_ids,
        version,
        type,
        qos_config,
        conf,
    ):
        """
        Build body for create volume Local request.
        :param lun_name: name of lun
        :param target_name: nameof target
        :param capacity: capacity of volume
        :param server_ids: server ids
        :param version: system version
        :param type: system type
        :param conf: driver config
        :return: dict
        """
        if (
            conf.storage_mode != "Local"
            and conf.storage_mode != "Cache"
            and conf.storage_mode != "Storage"
        ):
            raise exception.InvalidParameterValue(
                "Invalid config of storage_mode, it should be Local, Cache or Storage"
            )
        d = {
            "storageMode": conf.storage_mode,
            "lunName": lun_name,
            "targetName": target_name,
            "config": {},
        }
        if capacity:
            d["capacity"] = capacity
        cls._build_create_config_body(d, server_ids, version, type, qos_config, conf)
        cls._build_create_cloud_body(d, conf)
        return d

    @classmethod
    def _build_create_base_config_body(cls, d, conf):
        if conf.sector_size != -1:
            d["config"]["sectorSize"] = conf.sector_size
        if len(conf.local_storage_class) != 0:
            d["config"]["localStorageClass"] = conf.local_storage_class
        if len(conf.high_availability) != 0:
            d["config"]["highAvailability"] = conf.high_availability
        if len(conf.write_policy) != 0:
            d["config"]["writePolicy"] = conf.write_policy
        if conf.ec_fragment_size != -1:
            d["config"]["ECfragmentSize"] = conf.ec_fragment_size
        if len(conf.stor_path) != 0:
            d["config"]["path"] = conf.stor_path
        if conf.min_replica != -1:
            d["config"]["minReplica"] = conf.min_replica
        if conf.group_size != -1:
            d["config"]["groupSize"] = conf.group_size
        if conf.manifest_ec_enabled is not None:
            d["config"]["manifestEcEnabled"] = conf.manifest_ec_enabled
        if conf.manifest_ec_cell_size != -1:
            d["config"]["manifestEcCellSize"] = conf.manifest_ec_cell_size

    @classmethod
    def _build_create_config_body(cls, d, server_ids, version, type, qos_config, conf):
        cls._build_create_base_config_body(d, conf)
        if len(conf.pool) > 0:
            d["config"]["pool"] = conf.pool
        if len(conf.cache_pool) > 0:
            d["config"]["cachePool"] = conf.cache_pool
        if (
            len(conf.redundancy_overlap) != 0
            and compare_versions(version, "3.8.0alpha0") >= 0
            and type == "Cluster"
        ):
            d["config"]["redundancyOverlap"] = conf.redundancy_overlap

        if len(server_ids) > 0:
            server_affinity = {"autoFailback": "Enabled", "priority": server_ids}
            d["config"]["serverAffinity"] = server_affinity

        if qos_config is not None:
            d["config"]["qosPolicy"] = qos_config

    @classmethod
    def _build_create_cloud_body(cls, d, conf):
        if conf.storage_mode == "Local":
            return

        d["cloud"] = {}
        if len(conf.cloud_bucket_name) > 0:
            d["cloud"]["bucketName"] = conf.cloud_bucket_name
        if len(conf.cloud_prefix) > 0:
            d["cloud"]["prefix"] = conf.cloud_prefix
        if len(conf.cloud_access_key) > 0:
            d["cloud"]["accessKey"] = conf.cloud_access_key
        if len(conf.cloud_secret_key) > 0:
            d["cloud"]["secretKey"] = conf.cloud_secret_key
        if len(conf.cloud_endpoint) > 0:
            d["cloud"]["endpoint"] = conf.cloud_endpoint
        if len(conf.cloud_object_size) > 0:
            d["cloud"]["objectSize"] = conf.cloud_object_size
        if len(conf.cloud_storage_class) > 0:
            d["cloud"]["storageClass"] = conf.cloud_storage_class
        if len(conf.cloud_compression) > 0:
            d["cloud"]["compression"] = conf.cloud_compression
        if len(conf.cloud_sign_version) > 0:
            d["cloud"]["signVersion"] = conf.cloud_sign_version
        if len(conf.cloud_region) > 0:
            d["cloud"]["region"] = conf.cloud_region
        if len(conf.cloud_index_range) > 0:
            d["cloud"]["indexRange"] = conf.cloud_index_range

    @classmethod
    def build_snapshot_request_body(cls, snapshot_name, lun_name, reclaim_policy):
        """
        Build body for create volume request.
        :param snapshot_name: name of target
        :param lun_name: name of lun
        :param reclaim_policy: reclaim policy. Delete / Retain
        :return: body. type: json string
        """
        d = {
            "snapshotName": snapshot_name,
            "lunName": lun_name,
            "reclaimPolicy": reclaim_policy,
        }
        return json.dumps(d)
