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

import random
import time
import json
from oslo_log import log as logging

from cinder import exception
from cinder import interface
from cinder import context
from cinder.volume import driver
from cinder import objects
import threading

import sys
from .conf import StorConf
from .util import DriverUtil
from .util import CacheManager
from .util import trace_run_time
from .util import retry
from ..management_api.util import compare_versions
from ..management_api import api
from ..management_api import url_manager
from . import volume_lock
import re

LOG = logging.getLogger(__name__)


@interface.volumedriver
class StorDriver(driver.ISCSIDriver):
    """stor storage driver class."""

    VENDOR = "CLOUD.STOR"
    VERSION = "@VERSION_TO_BE_REPLACED@"
    PROTOCOL = "iSCSI"

    API_TIMEOUT = 480
    API_TIMEOUT_BUFFER = 10
    FAULT_DOMAIN_SERVER = "server"
    FAULT_DOMAIN_PATH = "path"

    REVERT_SNAPSHOT_API_RETRY_COUNT = 10
    REVERT_SNAPSHOT_API_RETRY_INTERVAL = 3
    FLATTEN_RESULT_CHECK_INTERVAL = 3
    SNAPSHOT_CREATE_STATUS_CHECK_INTERVAL = 3
    SNAPSHOT_CREATE_STATUS_CHECK_COUNT = 20

    STOR_MSG_FORMAT = "STOR_LOG {msg}"

    def __init__(self, *args, **kwargs):
        """
        initializations
        :param args:
        :param kwargs:
        """
        super(StorDriver, self).__init__(*args, **kwargs)
        self.snapshot_update_thread = None
        self.snapshot_update_interval = 900
        self.configuration.append_config_values(StorConf.stor_opts)

    @staticmethod
    def get_driver_options():
        """
        Get driver options.
        :return: stor opts. type: stor_opts
        """
        return StorConf.stor_opts

    @trace_run_time
    def do_setup(self, context):
        """
        Do setup work of the driver.
        :param context:
        :return:
        """
        StorConf.check_conf(self.configuration)
        url_manager.UrlManager.set_instance(self.configuration)
        CacheManager.set_cache(self.configuration)
        self._start_snapshot_updater()

    def _start_snapshot_updater(self):
        LOG.info("STOR_LOG Starting snapshot update thread")
        self.snapshot_update_thread = threading.Thread(
            target=self._periodic_snapshot_update
        )
        self.snapshot_update_thread.daemon = True
        self.snapshot_update_thread.start()

    def _periodic_snapshot_update(self):
        while True:
            try:
                time.sleep(self.snapshot_update_interval)
                self._update_snapshots()
            except Exception as e:
                LOG.error("STOR_LOG Error during periodic snapshot update: %s", e)
                time.sleep(60)

    def _update_snapshots(self):
        LOG.info("STOR_LOG Starting snapshot metadata update")
        list_snapshot = api.QuerySnapshotRequest(None, self.configuration)
        result = list_snapshot.do_request(print_response_log=False)
        if "snapshots" in result and len(result["snapshots"]) > 0:
            stor_snapshots = {
                sn["snapshotName"][len("snapshot-"):]: sn["snapshotSize"]
                for sn in result["snapshots"]
                if sn["snapshotName"].startswith("snapshot-")
            }
            LOG.info("STOR_LOG list stor snapshot, %s", len(stor_snapshots))
        else:
            LOG.info("STOR_LOG list stor snapshot is none")
            return

        ctx = context.get_admin_context()
        volumes = objects.VolumeList.get_all_by_host(ctx, host=self.host)
        LOG.info(
            "STOR_LOG get volumes by host. %s, %d volumes", self.host, len(volumes)
        )

        self._update_snapshots_meta(volumes, stor_snapshots)

    def _update_snapshots_meta(self, volumes, stor_snapshots):
        updated_count = 0
        for volume in volumes:
            volume_snapshots = volume.snapshots
            LOG.debug(
                "STOR_LOG get volume_snapshots. name:%s, snapshots: %s",
                volume.name,
                volume_snapshots,
            )
            for snapshot in volume_snapshots:
                updated_count += self._update_single_snapshot(snapshot, stor_snapshots)
        LOG.info(
            "STOR_LOG Completed snapshot update for volume. Updated %d snapshots.",
            updated_count,
        )

    def _update_single_snapshot(self, snapshot, stor_snapshots):
        snapshot_id = snapshot.id
        if snapshot_id in stor_snapshots:
            if str(stor_snapshots[snapshot_id]) != snapshot.metadata.get(
                    "snapshot_size", ""
            ):
                LOG.info(
                    "STOR_LOG cinder snapshot %s, old metadata %s",
                    snapshot_id,
                    snapshot.metadata,
                )
                new_metadata = dict(snapshot.metadata) if snapshot.metadata else {}
                new_metadata.update({"snapshot_size": stor_snapshots[snapshot_id]})
                snapshot.metadata = new_metadata
                snapshot.save()
                LOG.info(
                    "STOR_LOG cinder snapshot %s, new metadata %s",
                    snapshot_id,
                    snapshot.metadata,
                )
                return 1
        else:
            LOG.warn(
                "STOR_LOG cinder snapshot %s is not in stor snapshot.", snapshot_id
            )
        return 0

    def _check_volume(self, lun_name):
        """
        Query volume info.
        :param lun_name: name of lun
        :return: volume info of the Stor api
        """
        request = api.QueryVolumeRequest(lun_name, self.configuration)
        return request.do_request()

    @trace_run_time
    def check_for_setup_error(self):
        """
        Do check to make sure service is available.
        :return:
        """
        return

    @trace_run_time
    def create_volume(self, volume):
        """
        Create volume in the Stor.
        :param volume: volume info
        :return:
        """
        with volume_lock.VolumeLock(volume["name"]):
            lun_name = DriverUtil.get_stor_lun_name(volume["name"])
            create_flags = {"lun_created": False, "target_created": False}
            try:
                self._create_volume(volume, lun_name, create_flags)
            except Exception:
                if create_flags.get("lun_created"):
                    self._delete_volume(volume)
                elif create_flags.get("target_created"):
                    self._delete_target(lun_name)
                raise

    def _create_volume(self, volume, lun_name, create_flags):
        start_time = time.time()
        LOG.info(
            "STOR_LOG Start to create volume: name:{name}, lun_name:{lun}, size:{size}".format(
                name=volume["name"], lun=lun_name, size=volume["size"]
            )
        )
        size_gb = volume["size"]
        DriverUtil.check_lun_name(lun_name)
        target_name = lun_name

        server_ids = self._get_server_ids(lun_name, self.configuration)

        create_target = api.CreateTargetRequest(
            target_name, server_ids, self.configuration
        )
        create_target.do_request()
        create_flags["target_created"] = True

        version, stor_type = self._get_system_version(lun_name)

        volume.metadata[DriverUtil.METADATA_KEY_OF_LUN_NAME] = lun_name
        volume.metadata[DriverUtil.METADATA_KEY_OF_TARGET_NAME] = lun_name
        volume.save()

        qos_config = DriverUtil.get_qos_stor_config_from_volume_type(
            context, volume.volume_type, version, lun_name
        )
        request = api.CreateVolumeRequest(
            target_name,
            lun_name,
            size_gb,
            server_ids,
            version,
            stor_type,
            qos_config,
            self.configuration,
        )
        lun_info = request.do_request()
        create_flags["lun_created"] = True

        if (
                DriverUtil.is_integer_string_valid_and_greater_than(
                    self.configuration.redundancy_overlap, 1
                )
                and compare_versions(version, "3.8.0alpha0") < 0
                and stor_type == "Cluster"
        ):
            try:
                request = api.TuneVolumeRequest(lun_name, self.configuration)
                request.do_request()
            except Exception as e:
                LOG.warn(
                    (
                        "STOR_LOG Param 'redundancy_overlap' is unnecessary as stor backend is standalone. "
                        "Lun is {lun}. Error is {error}"
                    ).format(lun=lun_name, error=repr(e))
                )

        lun_has_active_target, time_left, try_cnt = self._wait_lun_for_active(
            lun_name, lun_info, start_time
        )

        if lun_has_active_target:
            LOG.info(
                "STOR_LOG Suc to check 'Active' target for {lun}. {seconds_left}s left. Retry cnt is {try_cnt}".format(
                    lun=lun_name, seconds_left=time_left, try_cnt=try_cnt
                )
            )
        else:
            LOG.warn(
                "STOR_LOG Fail to check 'Active' target for {lun}. {seconds_left}s left. Retry cnt is {try_cnt}".format(
                    lun=lun_name, seconds_left=time_left, try_cnt=try_cnt
                )
            )
            raise exception.VolumeDriverException(
                "Fail to check 'Active' target for {lun}".format(lun=lun_name)
            )

    def _wait_lun_for_active(self, lun_name, lun_info, start_time):
        lun_has_active_target = False
        try_cnt = 0
        time_left = self.API_TIMEOUT - int(time.time() - start_time)
        if self._lun_has_active_target(lun_info):
            lun_has_active_target = True
            return lun_has_active_target, time_left, try_cnt

        while time_left > self.API_TIMEOUT_BUFFER and not lun_has_active_target:
            try:
                request = api.QueryVolumeRequest(lun_name, self.configuration)
                lun_info = request.do_request()
                if self._lun_has_active_target(lun_info):
                    lun_has_active_target = True
                    break
                LOG.warn(
                    (
                        "STOR_LOG Fail to check 'Active' target for {lun}. "
                        "Left time is {seconds_left}. Retry cnt is {try_cnt}"
                    ).format(lun=lun_name, seconds_left=time_left, try_cnt=try_cnt)
                )
            except Exception as e:
                LOG.warn(
                    (
                        "STOR_LOG Fail to check 'Active' target for {lun}. "
                        "Left time is {seconds_left}. Retry cnt is {try_cnt}. Error is {error}"
                    ).format(
                        lun=lun_name,
                        seconds_left=time_left,
                        try_cnt=try_cnt,
                        error=repr(e),
                    )
                )
            time.sleep(2)
            time_left = self.API_TIMEOUT - int(time.time() - start_time)
            try_cnt += 1
        return lun_has_active_target, time_left, try_cnt

    def _lun_has_active_target(self, lun_info):
        if "iSCSITargets" in lun_info and len(lun_info["iSCSITargets"]) > 0:
            for target in lun_info["iSCSITargets"]:
                if "status" in target and target["status"] == "Active":
                    return True
        return False

    def _get_server_ids(self, lun_name, conf):
        """
        get server ids according fault_domains and server_numbers
        :param lun_name: lun name
        :param conf: driver config
        :return: selected_fault_domains_server_ids
        """
        selected_fault_domains_server_ids = []
        server_numbers = 2
        if conf.server_numbers != -1:
            if conf.server_numbers <= 1:
                msg = "server numbers invalid, server_numbers={server_numbers}, volume={lun_name}".format(
                    server_numbers=conf.server_numbers, lun_name=lun_name
                )
                LOG.error(self.STOR_MSG_FORMAT.format(msg=msg))
                raise exception.VolumeDriverException(msg)
            server_numbers = conf.server_numbers

        if len(conf.fault_domains) == 0:
            return selected_fault_domains_server_ids

        for domain in conf.fault_domains:
            if domain.strip() == "":
                msg = "fault domains invalid, fault_domains={fault_domains}, volume={lun_name}".format(
                    fault_domains=conf.fault_domains, lun_name=lun_name
                )
                LOG.error(self.STOR_MSG_FORMAT.format(msg=msg))
                raise exception.VolumeDriverException(msg)
        fault_domain_list = conf.fault_domains

        if server_numbers < len(fault_domain_list):
            msg = (
                "server numbers {server_numbers} should be greater than or equal to num of fault domains "
                "{num}, volume {lun_name}".format(
                    server_numbers=server_numbers,
                    num=len(fault_domain_list),
                    lun_name=lun_name,
                )
            )
            LOG.error(self.STOR_MSG_FORMAT.format(msg=msg))
            raise exception.VolumeDriverException(msg)

        pool_name = "default"
        if len(conf.cache_pool) != 0:
            pool_name = conf.cache_pool
        elif len(conf.pool) != 0:
            pool_name = conf.pool

        # query storage pool
        request = api.QueryStoragePoolRequest(pool_name, self.configuration)
        storagepool_info = request.do_request()
        topology = storagepool_info["topology"]
        fault_domain_server_map = {}
        self._recursive_scan_topology(
            fault_domain_list, topology, fault_domain_server_map, "", lun_name
        )
        LOG.info(
            "STOR_LOG show topology info {pool_name}. Fault domains: {fault_domain_list}. Topology: {topology}. "
            "Servers: {fault_domain_server_map}. Volume {lun_name}".format(
                pool_name=pool_name,
                fault_domain_list=fault_domain_list,
                topology=topology,
                fault_domain_server_map=fault_domain_server_map,
                lun_name=lun_name,
            )
        )

        for fault_domain in fault_domain_list:
            servers = fault_domain_server_map.get(fault_domain)
            if not servers or len(servers) == 0:
                msg = "Failed to find servers in fault domain {fault_domain}. Volume {lun_name}".format(
                    fault_domain=fault_domain, lun_name=lun_name
                )
                LOG.error(self.STOR_MSG_FORMAT.format(msg=msg))
                raise exception.VolumeDriverException(msg)
            try:
                import secrets
                server = secrets.choice(servers)
            except ImportError:
                import random
                secure_random = random.SystemRandom()
                server = secure_random.choice(servers)
            selected_fault_domains_server_ids.append(server["serverId"])
        LOG.info(
            "STOR_LOG show the selected server {server_ids}, volume {lun_name}".format(
                server_ids=selected_fault_domains_server_ids, lun_name=lun_name
            )
        )
        return selected_fault_domains_server_ids

    def _recursive_scan_topology(
            self,
            fault_domains_list,
            topologies,
            fault_domains_server_map,
            matched_fault_domain,
            lun_name,
    ):
        """
        Recursively scans the topology and builds the fault domain server map.

        :param fault_domains_list: List of fault domains to match.
        :param topologies: List of topology dictionaries to scan.
        :param fault_domains_server_map: Dictionary mapping fault domains to their servers.
        :param matched_fault_domain: The currently matched fault domain.
        """
        if not topologies or len(topologies) <= 0:
            return

        for topology in topologies:
            self._scan_single_topology(
                topology,
                fault_domains_list,
                fault_domains_server_map,
                matched_fault_domain,
                lun_name,
            )

    def _scan_single_topology(
            self,
            topology,
            fault_domains_list,
            fault_domains_server_map,
            matched_fault_domain,
            lun_name,
    ):
        # Skip if type is empty or matches FAULT_DOMAIN_PATH
        if (
                topology.get("type", "") == ""
                or topology.get("type") == self.FAULT_DOMAIN_PATH
        ):
            return

        current_matched_fault_domain = matched_fault_domain
        matched_fault_domains = self._topopoly_name_contains(
            fault_domains_list, topology.get("fullname", "")
        )

        # Handle duplicate fault domains
        if len(matched_fault_domains) > 1:
            msg = (
                "Failed to scan topology of storage pool, as fault domain {matched_fault_domains} duplicates. "
                "lun_name {lun_name}".format(
                    matched_fault_domains=matched_fault_domains, lun_name=lun_name
                )
            )
            LOG.error(self.STOR_MSG_FORMAT.format(msg=msg))
            raise exception.VolumeDriverException(msg)
        elif len(matched_fault_domains) > 0:
            matched = matched_fault_domains[0]
            if matched in fault_domains_server_map:
                msg = (
                    "Failed to scan topology of storage pool, as fault domain {matched} duplicates. "
                    "lun_name {lun_name}".format(matched=matched, lun_name=lun_name)
                )
                LOG.error(self.STOR_MSG_FORMAT.format(msg=msg))
                raise exception.VolumeDriverException(msg)
            current_matched_fault_domain = matched

        # If the topology type is FAULT_DOMAIN_SERVER, add it to the server list
        if topology.get("type") == self.FAULT_DOMAIN_SERVER:
            if len(current_matched_fault_domain) > 0:
                if current_matched_fault_domain not in fault_domains_server_map:
                    fault_domains_server_map[current_matched_fault_domain] = []
                fault_domains_server_map[current_matched_fault_domain].append(topology)

        # Recursively process child nodes
        child_nodes = topology.get("childNodes", [])
        self._recursive_scan_topology(
            fault_domains_list,
            child_nodes,
            fault_domains_server_map,
            current_matched_fault_domain,
            lun_name,
        )

    def _topopoly_name_contains(self, slice, fullname):
        """
        Check if the `fullname` contains any of the strings in `slice`.

        :param slice: A list of strings to check against.
        :param fullname: The string to check for matches.
        :return: A list of matching strings from `slice`.
        """
        namelist = []
        for v in slice:
            if v == fullname or fullname.endswith(":" + v):
                namelist.append(v)
        return namelist

    @retry
    def _delete_target(self, target_name):
        """
        Delete Stor target.
        :param target_name: name of the target
        :return:
        """
        try:
            request = api.DeleteTargetRequest(target_name, self.configuration)
            request.do_request()
            LOG.info(
                "STOR_LOG Suc to delete target {target_name}".format(
                    target_name=target_name
                )
            )
        except exception.VolumeDriverException as e:
            m = DriverUtil.get_msg_from_exception(
                exception.VolumeDriverException().msg, e.msg
            )
            LOG.info(
                "STOR_LOG Get exception when sending delete target request:{msg}".format(
                    msg=m
                )
            )
            m = json.loads(m)
            if m["resp_code"] == 409:
                raise
            else:
                return None

    @trace_run_time
    def delete_volume(self, volume):
        """
        Delete volume from Stor
        :param volume: volume info
        :return:
        """
        with volume_lock.VolumeLock(volume["name"]):
            lun_name, _ = DriverUtil.get_target_name_and_lun_name(volume)
            lun_info = None
            try:
                request = api.QueryVolumeRequest(lun_name, self.configuration)
                lun_info = request.do_request()
                LOG.info(
                    "STOR_LOG Query current lun {lun_name} detail.".format(
                        lun_name=lun_name
                    )
                )
            except exception.VolumeDriverException as e:
                m = DriverUtil.get_msg_from_exception(
                    exception.VolumeDriverException().msg, e.msg
                )
                m = json.loads(m)
                if m["resp_code"] != 404:
                    raise e
                else:
                    LOG.info(
                        "STOR_LOG Suc to delete as lun {lun_name} no longer exists.".format(
                            lun_name=lun_name
                        )
                    )
                    return

            snapshots, backup_snapshot_exists, force_delete_lun = (
                self._get_snapshots_before_delete_volume(lun_info, lun_name)
            )
            clone_luns = self._flatten_and_delete(snapshots, lun_name)
            if len(clone_luns) == 0:
                LOG.info(
                    "STOR_LOG Lun {lun_name} has no sub clone luns.".format(
                        lun_name=lun_name
                    )
                )
            else:
                force_delete_lun = "true"

            if backup_snapshot_exists:
                LOG.info(
                    "STOR_LOG The related backup exists. Do not delete the LUN {lun_name}."
                    " Update the reclaim policy to 'Delete'.".format(lun_name=lun_name)
                )
                request = api.SetVolumeRequest(lun_name, "Delete", self.configuration)
                request.do_request()
            else:
                self._delete_volume(volume, force=force_delete_lun)

    def _get_snapshots_before_delete_volume(self, lun_info, lun_name):
        snapshots = []
        backup_snapshot_exists = False
        force_delete_lun = "false"
        if not self._has_snapshots_with_lun(lun_info):
            return snapshots, backup_snapshot_exists, force_delete_lun

        for snapshot in DriverUtil.traverse_snapshots(
                lun_info["snapshots"]["lunSnapshots"]
        ):
            snapshot_name = snapshot["snapshotName"]
            LOG.info(
                "STOR_LOG Got {snapshot_name} under {lun_name}.".format(
                    lun_name=lun_name, snapshot_name=snapshot_name
                )
            )
            if snapshot_name.startswith(
                    DriverUtil.TEMP_STOR_BACKUP_SNAPSHOT_NAME_PREFIX
            ):
                request = api.QuerySnapshotRequest(snapshot_name, self.configuration)
                snapshot_detail = request.do_request()
                if "clones" in snapshot_detail and len(snapshot_detail["clones"]) > 0:
                    backup_snapshot_exists = True
                else:
                    LOG.warn(
                        "STOR_LOG Delete residual backup snapshot {snapshot_name} under {lun_name}.".format(
                            lun_name=lun_name, snapshot_name=snapshot_name
                        )
                    )
                    self._delete_snapshot(snapshot_name, lun_name)
                continue
            if snapshot_name.startswith(DriverUtil.TEMP_STOR_SNAPSHOT_NAME_PREFIX):
                snapshots.append(snapshot)
            else:
                snapshot_exists, force_delete_lun = (
                    self._query_snapshot_and_force_delete(snapshot_name, lun_name)
                )
                if snapshot_exists:
                    raise exception.VolumeDriverException(
                        message="Failed to delete lun {lun_name} as it has OpenStack snapshot {snapshot_name}".format(
                            lun_name=lun_name, snapshot_name=snapshot_name
                        )
                    )
        return snapshots, backup_snapshot_exists, force_delete_lun

    def _query_snapshot_and_force_delete(self, snapshot_name, lun_name):
        snapshot_exists = False
        force_delete_lun = "false"
        try:
            request = api.QuerySnapshotRequest(snapshot_name, self.configuration)
            snap_detail = request.do_request()
            if "status" in snap_detail and snap_detail["status"] == "Deleting":
                LOG.info(
                    "STOR_LOG The snapshot {snapshot_name} under the LUN {lun_name} "
                    "in OpenStack is being deleted.".format(
                        snapshot_name=snapshot_name, lun_name=lun_name
                    )
                )
            elif (
                    "reclaimPolicy" in snap_detail
                    and snap_detail["reclaimPolicy"] == "Delete"
            ):
                force_delete_lun = "true"
                LOG.info(
                    "STOR_LOG The snapshot {snapshot_name} under the LUN {lun_name} "
                    "in OpenStack is being reclaimed.".format(
                        snapshot_name=snapshot_name, lun_name=lun_name
                    )
                )
            else:
                snapshot_exists = True
        except exception.VolumeDriverException as e:
            m = DriverUtil.get_msg_from_exception(
                exception.VolumeDriverException().msg, e.msg
            )
            m = json.loads(m)
            if m["resp_code"] != 404:
                LOG.warn(
                    "STOR_LOG Failed to query snapshot during lun deletion:{msg}. ".format(
                        msg=m
                    )
                )
                raise e
            else:
                LOG.info(
                    "STOR_LOG The OpenStack snapshot {snapshot_name} was ultimately deleted. {lun_name}".format(
                        snapshot_name=snapshot_name, lun_name=lun_name
                    )
                )
        return snapshot_exists, force_delete_lun

    def _flatten_and_delete(self, snapshots, lun_name):
        clone_luns = []
        if len(snapshots) <= 0:
            LOG.info(
                "STOR_LOG Lun {lun_name} has no sub snapshots.".format(
                    lun_name=lun_name
                )
            )
            return clone_luns

        for snapshot in snapshots:
            snapshot_name = snapshot["snapshotName"]
            request = api.QuerySnapshotRequest(snapshot_name, self.configuration)
            snapshot_detail = request.do_request()
            if "clones" not in snapshot_detail or len(snapshot_detail["clones"]) <= 0:
                LOG.warn(
                    "STOR_LOG Delete residual clone snapshot {snapshot_name} under {lun_name}.".format(
                        lun_name=lun_name, snapshot_name=snapshot_name
                    )
                )
                self._delete_snapshot(snapshot_name, lun_name)
                continue
            for _, clone_lun in enumerate(snapshot_detail["clones"]):
                clone_lun_name = clone_lun["lunName"]
                clone_lun_status = clone_lun["status"]
                if (
                        clone_lun_status != "Deleting"
                        and clone_lun_status != "Flattening"
                        and clone_lun_status != "DeleteFailed"
                ):
                    request = api.FlattenCloneLunRequest(
                        clone_lun_name, self.configuration
                    )
                    request.do_request()
                clone_luns.append(clone_lun_name)

        return clone_luns

    def _delete_volume(self, volume, force="false"):
        lun_name, target_name = DriverUtil.get_target_name_and_lun_name(volume)
        LOG.info(
            "STOR_LOG Start to delete volume:{name} lun name:{lun}".format(
                name=volume["name"], lun=lun_name
            )
        )
        # get system version
        version, _ = self._get_system_version(volume)
        # disable volume
        try:
            if compare_versions(version, "3.9.0alpha0") < 0:
                request = api.DisableVolumeRequest(lun_name, self.configuration)
                request.do_request()
        except Exception as e:
            LOG.warn(
                "STOR_LOG Get exception when sending disable volume request, err={err}, lun={lun}".format(
                    err=repr(e), lun=lun_name
                )
            )

        # send request
        try:
            request = api.DeleteVolumeRequest(lun_name, self.configuration, force=force)
            request.do_request()
        except Exception as e:
            LOG.warn(
                "STOR_LOG Get exception when sending delete volume request, err={err}, lun={lun}".format(
                    err=repr(e), lun=lun_name
                )
            )

        lun_info = None
        lun_deleted = False
        try:
            request = api.QueryVolumeRequest(lun_name, self.configuration)
            lun_info = request.do_request()
        except exception.VolumeDriverException as e:
            m = DriverUtil.get_msg_from_exception(
                exception.VolumeDriverException().msg, e.msg
            )
            m = json.loads(m)
            if m["resp_code"] != 404:
                LOG.info(
                    "STOR_LOG Failed to query lun after lun deletion:{msg}".format(
                        msg=m
                    )
                )
                raise e
            else:
                lun_deleted = True
        except Exception as e:
            LOG.info(
                "STOR_LOG Failed to query lun after lun deletion. Error is {e}".format(
                    e=repr(e)
                )
            )
            raise e

        if not lun_deleted and (
                lun_info is None
                or "status" not in lun_info
                or lun_info["status"] != "Deleting"
        ):
            LOG.info(
                "STOR_LOG Failed to delete lun {lun_name} as the status is not 'Deleting'. Lun info is {lun_info}".format(
                    lun_name=lun_name, lun_info=lun_info
                )
            )
            raise exception.VolumeDriverException(
                message="Failed to delete lun {lun_name} as the status is not 'Deleting'".format(
                    lun_name=lun_name
                )
            )

        self._delete_target(target_name)

    def _has_snapshots_with_lun(self, lun_info):
        if lun_info is None:
            return False

        snapshots = lun_info.get("snapshots", {})
        lun_snapshots = snapshots.get("lunSnapshots", [])

        return len(lun_snapshots) > 0

    def _get_system_version(self, lun_name):
        return DriverUtil.get_system_version(lun_name, self.configuration)

    @trace_run_time
    def extend_volume(self, volume, new_size):
        """
        Extend volume to new size.
        :param volume: volume info
        :param new_size: size of volume will to extend
        :return:
        """
        with volume_lock.VolumeLock(volume["name"]):
            lun_name, _ = DriverUtil.get_target_name_and_lun_name(volume)

            # check volume exist
            res = self._check_volume(lun_name)
            if sys.version_info[0] == 2:
                if long(res["capacity"]) >= new_size:
                    msg = "Check param: new size of volume ({new_size}) must be larger than old size ({old_size})".format(
                        new_size=new_size, old_size=res["capacity"]
                    )
                    LOG.info(self.STOR_MSG_FORMAT.format(msg=msg))
            else:
                if int(res["capacity"]) >= new_size:
                    msg = "Check param: new size ({new_size}) of volume must be larger than old size ({old_size})".format(
                        new_size=new_size, old_size=res["capacity"]
                    )
                    LOG.info(self.STOR_MSG_FORMAT.format(msg=msg))

            # send request
            request = api.ExpandVolumeRequest(lun_name, new_size, self.configuration)
            request.do_request()

    @trace_run_time
    @retry
    def initialize_connection(self, volume, connector):
        """
        Initializes the connection and returns connection info.
        :param volume: volume info
        :param connector: connecter info
        :return: iSCSI target info. type: dict.

        The iscsi driver returns a driver_volume_type of 'iscsi'.
        The format of the driver data is defined in _get_iscsi_properties.
        Example return value::

            {
                'driver_volume_typ'e': 'iscsi',
                'data': {
                    'target_discovered': True,
                    'target_iqn': 'iqn.2010-10.org.openstack:volume-00000001',
                    'target_portal': '127.0.0.0.1:3260',
                    'volume_id': 1,
                    'discard': False,
                }
            }

        If the backend driver supports multiple connections for multipath and
        for single path with failover, "target_portals", "target_iqns",
        "target_luns" are also populated::

            {
                'driver_volume_type': 'iscsi',
                'data': {
                    'target_discovered': False,
                    'target_iqn': 'iqn.2010-10.org.openstack:volume1',
                    'target_iqns': ['iqn.2010-10.org.openstack:volume1',
                                    'iqn.2010-10.org.openstack:volume1-2'],
                    'target_portal': '10.0.0.1:3260',
                    'target_portals': ['10.0.0.1:3260', '10.0.1.1:3260'],
                    'target_lun': 1,
                    'target_luns': [1, 1],
                    'volume_id': 1,
                    'discard': False,
                }
            }
        """
        # NOTE(jdg): Yes, this is duplicated in the volume/target
        # drivers, for now leaving it as there are 3'rd party
        # drivers that don't use target drivers, but inherit from
        # this base class and use this init data

        # query lun ,get iqn ip:port lunNumber
        # query target get chap user
        # if chap user and conf.chapuser id diff
        # reset target target chap user and password
        with volume_lock.VolumeLock(volume["name"]):
            lun_name, _ = DriverUtil.get_target_name_and_lun_name(volume)
            volume_info = self._check_volume(lun_name)
            multipath = connector.get("multipath", False)
            r = {
                "driver_volume_type": "iscsi",
                "data": self._ger_iscsi_info(volume, volume_info, multipath),
            }
            LOG.info(
                "STOR_LOG Show the connections: {msg}".format(
                    msg=str(
                        self._ger_iscsi_info_without_password(
                            volume, volume_info, multipath
                        )
                    )
                )
            )
            return r

    def _ger_iscsi_info_without_password(self, volume, volume_info, multipath):
        info = self._ger_iscsi_info(volume, volume_info, multipath)
        if (
                "auth_password" in info
                and info["auth_password"] is not None
                and len(info["auth_password"]) > 0
        ):
            info["auth_password"] = "--"
        return info

    def _ger_iscsi_info(self, volume, volume_info, multipath):
        """
        Get iSCSI info.
        :param volume: volume of the openstack input
        :param volume_info: volume info of stor api get
        :return: iSCSI target info . type: dict
        """
        try:
            properties = {}
            has_active = False
            iSCSITargets = volume_info["iSCSITargets"]
            properties["target_iqns"] = []
            properties["target_portals"] = []
            properties["target_luns"] = []

            if multipath:
                for iSCSITarget in iSCSITargets:
                    if iSCSITarget["status"] == "Active":
                        has_active = True
                    properties["target_iqns"].append(iSCSITarget["iqn"])
                    properties["target_portals"].append(
                        DriverUtil.get_match_ip_addr(self.configuration, iSCSITarget)
                    )
                    properties["target_luns"].append(volume_info["number"])
            else:
                for iSCSITarget in iSCSITargets:
                    if iSCSITarget["status"] == "Active":
                        has_active = True
                        properties["target_iqns"].append(iSCSITarget["iqn"])
                        properties["target_portals"].append(
                            DriverUtil.get_match_ip_addr(
                                self.configuration, iSCSITarget
                            )
                        )
                        properties["target_luns"].append(volume_info["number"])
                        break

            if not has_active:
                msg = "STOR_LOG Failed to get active target. volume_name:{name}, err: no Active lun in volume info".format(
                    name=volume.name
                )
                raise exception.VolumeDriverException(message=msg)

            properties["volume_id"] = volume["id"]
            properties["target_discovered"] = False
            properties["discard"] = False

            if self.configuration.stor_chap_user != "":
                properties["auth_method"] = "CHAP"
                properties["auth_username"] = self.configuration.stor_chap_user
                properties["auth_password"] = self.configuration.stor_chap_password
            return properties

        except Exception as e:
            msg = "_ger_iscsi_info failed. volume_name:{name},err:{err}".format(
                name=volume.name, err=repr(e)
            )
            raise exception.VolumeDriverException(message=msg)

    @trace_run_time
    def terminate_connection(self, volume, connector, **kwargs):
        """Terminate connection."""
        return

    def ensure_export(self, context, volume):
        """Synchronously recreates an export for a volume."""
        return

    def create_export(self, context, volume, connector):
        """Exports the volume.

        Can optionally return a Dictionary of changes
        to the volume object to be persisted.
        """
        return

    def remove_export(self, context, volume):
        """Removes an export for a volume."""
        return

    def clone_image(self, volume, image_location, image_id, image_meta, image_service):
        """Create a volume efficiently from an existing image.

        image_location is a string whose format depends on the
        image service backend in use. The driver should use it
        to determine whether cloning is possible.

        image_id is a string which represents id of the image.
        It can be used by the driver to introspect internal
        stores or registry to do an efficient image clone.

        image_meta is a dictionary that includes 'disk_format' (e.g.
        raw, qcow2) and other image attributes that allow drivers to
        decide whether they can clone the image without first requiring
        conversion.

        image_service is the reference of the image_service to use.
        Note that this is needed to be passed here for drivers that
        will want to fetch images from the image service directly.

        Returns a dict of volume properties eg. provider_location,
        boolean indicating whether cloning occurred
        """
        return None, False

    def migrate_volume(self, context, volume, host):
        """Migrate the volume to the specified host.

        Returns a boolean indicating whether the migration occurred, as well as
        model_update.

        :param context: Context
        :param volume: A dictionary describing the volume to migrate
        :param host: A dictionary describing the host to migrate to, where
                     host['host'] is its name, and host['capabilities'] is a
                     dictionary of its reported capabilities.
        """
        return False, None

    def manage_existing(self, volume, existing_ref):
        """Brings an existing backend storage object under Cinder management.

        existing_ref is passed straight through from the API request's
        manage_existing_ref value, and it is up to the driver how this should
        be interpreted.  It should be sufficient to identify a storage object
        that the driver should somehow associate with the newly-created cinder
        volume structure.

        There are two ways to do this:

        1. Rename the backend storage object so that it matches the,
           volume['name'] which is how drivers traditionally map between a
           cinder volume and the associated backend storage object.

        2. Place some metadata on the volume, or somewhere in the backend, that
           allows other driver requests (e.g. delete, clone, attach, detach...)
           to locate the backend storage object when required.

        If the existing_ref doesn't make sense, or doesn't refer to an existing
        backend storage object, raise a ManageExistingInvalidReference
        exception.

        The volume may have a volume_type, and the driver can inspect that and
        compare against the properties of the referenced backend storage
        object.  If they are incompatible, raise a
        ManageExistingVolumeTypeMismatch, specifying a reason for the failure.

        :param volume:       Cinder volume to manage
        :param existing_ref: Driver-specific information used to identify a
                             volume
        """
        return

    def manage_existing_get_size(self, volume, existing_ref):
        """Return size of volume to be managed by manage_existing.

        When calculating the size, round up to the next GB.

        :param volume:       Cinder volume to manage
        :param existing_ref: Driver-specific information used to identify a
                             volume
        :returns size:       Volume size in GiB (integer)
        """
        return

    def unmanage(self, volume):
        """Removes the specified volume from Cinder management.

        Does not delete the underlying backend storage object.

        For most drivers, this will not need to do anything.  However, some
        drivers might use this call as an opportunity to clean up any
        Cinder-specific configuration that they have associated with the
        backend storage object.

        :param volume: Cinder volume to unmanage
        """
        pass

    def create_volume_from_snapshot(self, volume, snapshot):
        """Creates a volume from a snapshot.

        If volume_type extra specs includes 'replication: <is> True'
        the driver needs to create a volume replica (secondary),
        and setup replication between the newly created volume and
        the secondary volume.
        """
        snapshot_name = snapshot["name"]
        volume_name = volume["name"]
        size = volume["size"]
        lun_name, _ = DriverUtil.get_target_name_and_lun_name(volume)

        if int(self.configuration.max_clone_depth) == 0:
            raise exception.VolumeDriverException(
                message="Volume cloning is prohibited due to configuration settings. "
                        "Snapshot name {snapshot_name}. {lun_name}".format(
                    snapshot_name=snapshot_name, lun_name=lun_name
                )
            )

        LOG.info(
            "STOR_LOG Start to create clone from snapshot. Volume name {volume_name}. Size {size}. "
            "Snapshot name {snapshot_name}. {lun_name}".format(
                snapshot_name=snapshot_name,
                volume_name=volume_name,
                size=size,
                lun_name=lun_name,
            )
        )
        with volume_lock.VolumeLock(volume_name):

            with volume_lock.VolumeLock(snapshot_name):
                LOG.info(
                    "STOR_LOG Got lock when creating clone from snapshot. Lun {lun_name}. Size {size}. "
                    "Snapshot name {snapshot_name}".format(
                        snapshot_name=snapshot_name, lun_name=lun_name, size=size
                    )
                )
                is_clone_lun_created = False
                is_target_created = False
                try:
                    server_ids = self._get_server_ids(lun_name, self.configuration)
                    create_target = api.CreateTargetRequest(
                        lun_name, server_ids, self.configuration
                    )
                    create_target.do_request()
                    is_target_created = True
                    version, stor_type = self._get_system_version(lun_name)
                    qos_config = DriverUtil.get_qos_stor_config_from_volume_type(
                        context, volume.volume_type, version, lun_name
                    )
                    request = api.CreateCloneLunRequest(
                        lun_name,
                        lun_name,
                        size,
                        snapshot_name,
                        self.configuration,
                        server_ids,
                        version,
                        stor_type,
                        qos_config,
                    )
                    clone_lun_resp = request.do_request()
                    is_clone_lun_created = True
                    if (
                            self.configuration.flatten_volume_from_snapshot.lower()
                            == "true"
                            or (
                            "cloneDepth" in clone_lun_resp
                            and int(clone_lun_resp["cloneDepth"])
                            > int(self.configuration.max_clone_depth)
                    )
                    ):
                        request = api.FlattenCloneLunRequest(
                            lun_name, self.configuration
                        )
                        request.do_request()
                except exception.VolumeDriverException:
                    if is_clone_lun_created:
                        self._delete_volume(volume)
                    elif is_target_created:
                        self._delete_target(lun_name)
                    raise

                volume.metadata[DriverUtil.METADATA_KEY_OF_LUN_NAME] = lun_name
                volume.metadata[DriverUtil.METADATA_KEY_OF_TARGET_NAME] = lun_name
                volume.save()

    def _check_snapshot_version(self, lun_name):
        version, _ = self._get_system_version(lun_name)
        if compare_versions(version, "3.9.0alpha0") < 0:
            raise NotImplementedError()

    def create_snapshot(self, snapshot):
        """Creates a snapshot."""
        snapshot_name = snapshot["name"]
        volume_name = snapshot["volume_name"]
        lun_name, _ = DriverUtil.get_target_name_and_lun_name(snapshot["volume"])

        self._check_snapshot_version(lun_name)
        LOG.info(
            "STOR_LOG Start to create snapshot. Volume name {volume_name}. "
            "Snapshot name {snapshot_name}. {lun_name}".format(
                snapshot_name=snapshot_name, volume_name=volume_name, lun_name=lun_name
            )
        )
        with volume_lock.VolumeLock(volume_name):
            with volume_lock.VolumeLock(snapshot_name):
                LOG.info(
                    "STOR_LOG Got lock when creating snapshot. Volume name {lun_name}. "
                    "Snapshot name {snapshot_name}".format(
                        snapshot_name=snapshot_name, lun_name=lun_name
                    )
                )
                request = api.CreateSnapshotRequest(
                    snapshot_name,
                    lun_name,
                    api.Request.SNAPSHOT_RECLAIM_POLICY_RETAIN,
                    self.configuration,
                )
                request.do_request()

    def _get_snapshot(self, snapshot_name, lun_name):
        snapshot_detail = None
        try:
            request = api.QuerySnapshotRequest(snapshot_name, self.configuration)
            snapshot_detail = request.do_request()
        except exception.VolumeDriverException as e:
            m = DriverUtil.get_msg_from_exception(
                exception.VolumeDriverException().msg, e.msg
            )
            m = json.loads(m)
            if m["resp_code"] != 404:
                LOG.error(
                    "STOR_LOG Failed to query snapshot before delete. {msg}. {lun_name}".format(
                        msg=m, lun_name=lun_name
                    )
                )
                raise e
            else:
                LOG.info(
                    "STOR_LOG Snapshot {name} does not exist. No need to delete. {lun_name}".format(
                        name=snapshot_name, lun_name=lun_name
                    )
                )
        return snapshot_detail

    def delete_snapshot(self, snapshot):
        """Deletes a snapshot."""
        snapshot_name = snapshot["name"]
        volume_name = snapshot["volume_name"]
        lun_name, _ = DriverUtil.get_target_name_and_lun_name(snapshot["volume"])
        try:
            self._check_snapshot_version(lun_name)
        except NotImplementedError as e:
            LOG.info(
                "STOR_LOG Snapshots are not supported, return success directly.  Volume name {volume_name}. "
                "Snapshot name {snapshot_name}. {lun_name}".format(
                    snapshot_name=snapshot_name,
                    volume_name=volume_name,
                    lun_name=lun_name,
                )
            )
            return
        LOG.info(
            "STOR_LOG Start to delete snapshot. Volume name {volume_name}. "
            "Snapshot name {snapshot_name}. {lun_name}".format(
                snapshot_name=snapshot_name, volume_name=volume_name, lun_name=lun_name
            )
        )
        with volume_lock.VolumeLock(volume_name):
            with volume_lock.VolumeLock(snapshot_name):
                LOG.info(
                    "STOR_LOG Got lock when deleting snapshot. Volume name {lun_name}. "
                    "Snapshot name {snapshot_name}".format(
                        snapshot_name=snapshot_name, lun_name=lun_name
                    )
                )
                snapshot_detail = self._get_snapshot(snapshot_name, lun_name)
                clone_lun_names = self._get_clones_from_snapshot(snapshot_detail)
                self._deal_delete_snapshot(snapshot_name, lun_name, clone_lun_names)

    def _deal_delete_snapshot(self, snapshot_name, lun_name, clone_lun_names):
        if len(clone_lun_names) > 0:
            request = api.SetSnapshotRequest(
                snapshot_name,
                api.Request.SNAPSHOT_RECLAIM_POLICY_DELETE,
                self.configuration,
            )
            request.do_request()
            for _, clone_lun_name in enumerate(clone_lun_names):
                request = api.FlattenCloneLunRequest(clone_lun_name, self.configuration)
                request.do_request()
            LOG.info(
                "STOR_LOG Snapshot {snapshot_name} will be deleted after flattening {clone_lun_names}".format(
                    snapshot_name=snapshot_name, clone_lun_names=clone_lun_names
                )
            )
            return
        try:
            self._delete_snapshot(snapshot_name, lun_name)
        except exception.VolumeDriverException as e:
            m = DriverUtil.get_msg_from_exception(
                exception.VolumeDriverException().msg, e.msg
            )
            m = json.loads(m)
            if "resp_content" not in m or "SnapshotReferenced" not in m["resp_content"]:
                raise e
            request = api.SetSnapshotRequest(
                snapshot_name,
                api.Request.SNAPSHOT_RECLAIM_POLICY_DELETE,
                self.configuration,
            )
            request.do_request()
            try:
                self._delete_snapshot(snapshot_name, lun_name)
            except exception.VolumeDriverException as e:
                m = DriverUtil.get_msg_from_exception(
                    exception.VolumeDriverException().msg, e.msg
                )
                m = json.loads(m)
                if (
                        "resp_content" not in m
                        or "SnapshotReferenced" not in m["resp_content"]
                ):
                    raise e
                LOG.info(
                    "STOR_LOG The snapshot {snapshot_name} under the LUN {lun_name} "
                    "in OpenStack is being reclaimed.".format(
                        snapshot_name=snapshot_name, lun_name=lun_name
                    )
                )

    def _get_clones_from_snapshot(self, snapshot_detail):
        clone_lun_names = []
        if (
                snapshot_detail is not None
                and "clones" in snapshot_detail
                and len(snapshot_detail["clones"]) > 0
        ):
            for _, clone_lun in enumerate(snapshot_detail["clones"]):
                clone_lun_name = clone_lun["lunName"]
                clone_lun_names.append(clone_lun_name)
        return clone_lun_names

    def _delete_snapshot(self, snapshot_name, lun_name):
        request = api.DeleteSnapshotRequest(snapshot_name, self.configuration)
        try:
            request.do_request()
            LOG.info(
                "STOR_LOG Suc to delete snapshot {snapshot_name}. {lun_name}".format(
                    snapshot_name=snapshot_name, lun_name=lun_name
                )
            )
        except exception.VolumeDriverException as e:
            m = DriverUtil.get_msg_from_exception(
                exception.VolumeDriverException().msg, e.msg
            )
            m = json.loads(m)
            if m["resp_code"] != 404:
                LOG.error(
                    "STOR_LOG Failed to delete snapshot:{msg}. {lun_name}".format(
                        msg=m, lun_name=lun_name
                    )
                )
                raise e
            else:
                LOG.info(
                    "STOR_LOG Snapshot {name} does not exist. No need to delete. {lun_name}".format(
                        name=snapshot_name, lun_name=lun_name
                    )
                )
        except Exception as e:
            LOG.error(
                "STOR_LOG Failed to delete snapshot:{e}. {lun_name}".format(
                    e=repr(e), lun_name=lun_name
                )
            )
            raise e

    def revert_to_snapshot(self, context, volume, snapshot):
        snapshot_name = snapshot["name"]
        volume_name = volume["name"]
        lun_name, _ = DriverUtil.get_target_name_and_lun_name(snapshot["volume"])
        self._check_snapshot_version(lun_name)
        LOG.info(
            "STOR_LOG Start to revert snapshot. Volume name {volume_name}. "
            "Snapshot name {snapshot_name}. {lun_name}".format(
                snapshot_name=snapshot_name, volume_name=volume_name, lun_name=lun_name
            )
        )
        with volume_lock.VolumeLock(volume_name):
            with volume_lock.VolumeLock(snapshot_name):
                LOG.info(
                    "STOR_LOG Got lock when reverting snapshot. Volume name {lun_name}. "
                    "Snapshot name {snapshot_name}".format(
                        snapshot_name=snapshot_name, lun_name=lun_name
                    )
                )
                retry_num = 0
                while True:
                    try:
                        request = api.RevertSnapshotRequest(
                            snapshot_name, self.configuration
                        )
                        request.do_request()
                        break
                    except exception.VolumeDriverException as e:
                        m = DriverUtil.get_msg_from_exception(
                            exception.VolumeDriverException().msg, e.msg
                        )
                        LOG.warn(
                            "STOR_LOG Get exception when reverting snapshot:{msg}. "
                            "Retry count {retry_num}. {lun_name}".format(
                                msg=m, retry_num=retry_num, lun_name=lun_name
                            )
                        )
                        m = json.loads(m)
                        if m["resp_code"] == 409 and m["resp_content"].find(
                                "creating snapshot"
                        ):
                            if retry_num > self.REVERT_SNAPSHOT_API_RETRY_COUNT:
                                raise
                            else:
                                time.sleep(self.REVERT_SNAPSHOT_API_RETRY_INTERVAL)
                                retry_num += 1
                                LOG.info(
                                    "STOR_LOG Retry to revert snapshot {snapshot_name}. "
                                    "Retry count {retry_num}. {lun_name}".format(
                                        snapshot_name=snapshot_name,
                                        retry_num=retry_num,
                                        lun_name=lun_name,
                                    )
                                )
                                continue
                        else:
                            raise
                DriverUtil.wait_for_normal_and_active_lun(lun_name, lun_name, self.configuration)
                LOG.info(
                    "STOR_LOG Suc to revert snapshot. Volume name {lun_name}. Retry count {retry_num}."
                    "Snapshot name {snapshot_name}".format(
                        snapshot_name=snapshot_name,
                        lun_name=lun_name,
                        retry_num=retry_num,
                    )
                )

    def snapshot_revert_use_temp_snapshot(self):
        return False

    def create_cloned_volume(self, volume, src_vref):
        """Creates a clone of the specified volume.

        If volume_type extra specs includes 'replication: <is> True' the
        driver needs to create a volume replica (secondary)
        and setup replication between the newly created volume
        and the secondary volume.
        """
        LOG.info("src_vref {src_vref}".format(src_vref=src_vref))
        LOG.info("volume {volume}".format(volume=volume))
        source_volume_name = src_vref["name"]
        source_size = src_vref["size"]
        new_volume_name = volume["name"]
        new_size = volume["size"]
        source_lun_name, source_target_name = DriverUtil.get_target_name_and_lun_name(
            src_vref
        )
        new_lun_name, _ = DriverUtil.get_target_name_and_lun_name(volume)

        if int(self.configuration.max_clone_depth) == 0:
            raise exception.VolumeDriverException(
                message="Volume cloning is prohibited due to configuration settings. "
                        "Source volume name {source_volume_name}. Source lun name {source_lun_name}".format(
                    source_volume_name=source_volume_name,
                    source_lun_name=source_lun_name,
                )
            )
        LOG.info(
            "STOR_LOG Start to create clone from source lun. "
            "Source name {source_volume_name}. Source size {source_size}. "
            "New name{new_volume_name}. New size {new_size}. Source lun name {source_lun_name}".format(
                source_volume_name=source_volume_name,
                source_size=source_size,
                new_volume_name=new_volume_name,
                new_size=new_size,
                source_lun_name=source_lun_name,
            )
        )
        with volume_lock.VolumeLock(source_volume_name):
            with volume_lock.VolumeLock(new_volume_name):
                self._create_cloned_volume(
                    volume, source_lun_name, new_lun_name, new_size
                )

    def _create_snapshot(self, snapshot_name, source_lun_name):
        try:
            request = api.CreateSnapshotRequest(
                snapshot_name,
                source_lun_name,
                api.Request.SNAPSHOT_RECLAIM_POLICY_DELETE,
                self.configuration,
            )
            request.do_request()
        except exception.VolumeDriverException as e:
            m = DriverUtil.get_msg_from_exception(
                exception.VolumeDriverException().msg, e.msg
            )
            m = json.loads(m)
            if (
                    "resp_content" not in m
                    or "SnapshotAlreadyExists" not in m["resp_content"]
            ):
                raise e

    def _wait_snapshot_normal(self, snapshot_name, new_lun_name):
        retry_cnt = 0
        while True:
            request = api.QuerySnapshotRequest(snapshot_name, self.configuration)
            snapshot_detail = request.do_request()
            if "Normal" == snapshot_detail["status"]:
                LOG.info(
                    "STOR_LOG Suc to check snapshot {snapshot_name} status is 'Normal'."
                    " Related lun {new_lun_name}. Retry cnt {retry_cnt}".format(
                        snapshot_name=snapshot_name,
                        new_lun_name=new_lun_name,
                        retry_cnt=retry_cnt,
                    )
                )
                break
            LOG.info(
                "STOR_LOG Check snapshot {snapshot_name} status {status}. "
                "Related lun {new_lun_name}. Retry cnt {retry_cnt}".format(
                    snapshot_name=snapshot_name,
                    status=snapshot_detail["status"],
                    new_lun_name=new_lun_name,
                    retry_cnt=retry_cnt,
                )
            )
            retry_cnt += 1
            if retry_cnt > self.SNAPSHOT_CREATE_STATUS_CHECK_COUNT:
                self._delete_snapshot(snapshot_name, new_lun_name)
                raise exception.VolumeDriverException(
                    "Fail to check 'Normal' snapshot for {lun}. Rollback.".format(
                        lun=new_lun_name
                    )
                )
            time.sleep(self.SNAPSHOT_CREATE_STATUS_CHECK_INTERVAL)

    def _create_target_and_clone(self, new_lun_name, volume, new_size, snapshot_name):
        is_clone_lun_created = False
        is_target_created = False
        try:
            server_ids = self._get_server_ids(new_lun_name, self.configuration)
            create_target = api.CreateTargetRequest(
                new_lun_name, server_ids, self.configuration
            )
            create_target.do_request()
            is_target_created = True
            version, stor_type = self._get_system_version(new_lun_name)
            qos_config = DriverUtil.get_qos_stor_config_from_volume_type(
                context, volume.volume_type, version, new_lun_name
            )
            request = api.CreateCloneLunRequest(
                new_lun_name,
                new_lun_name,
                new_size,
                snapshot_name,
                self.configuration,
                server_ids,
                version,
                stor_type,
                qos_config,
            )
            is_clone_lun_created = True
            clone_lun_resp = request.do_request()
            if self.configuration.flatten_volume_from_snapshot.lower() == "true" or (
                    "cloneDepth" in clone_lun_resp
                    and int(clone_lun_resp["cloneDepth"])
                    > int(self.configuration.max_clone_depth)
            ):
                request = api.FlattenCloneLunRequest(new_lun_name, self.configuration)
                request.do_request()
        except exception.VolumeDriverException as e:
            self._delete_snapshot(snapshot_name, new_lun_name)
            if is_clone_lun_created:
                self._delete_volume(volume)
            elif is_target_created:
                self._delete_target(new_lun_name)
            raise

    def _create_cloned_volume(self, volume, source_lun_name, new_lun_name, new_size):
        LOG.info(
            "STOR_LOG Got lock when creating clone {new_lun_name} from source lun {source_lun_name}. ".format(
                source_lun_name=source_lun_name, new_lun_name=new_lun_name
            )
        )
        snapshot_name = DriverUtil.TEMP_STOR_SNAPSHOT_NAME_PREFIX + new_lun_name
        self._create_snapshot(snapshot_name, source_lun_name)
        self._wait_snapshot_normal(snapshot_name, new_lun_name)
        self._create_target_and_clone(new_lun_name, volume, new_size, snapshot_name)

        volume.metadata[DriverUtil.METADATA_KEY_OF_LUN_NAME] = new_lun_name
        volume.metadata[DriverUtil.METADATA_KEY_OF_TARGET_NAME] = new_lun_name
        volume.save()

    def _update_volume_stats(self):
        """
        Update the backend stats including driver info and pools info.
        :return: volume status. type: dict
        """
        # update the backend stats
        """
        {
            'vendor_name': 'CLOUD.STOR',
            'driver_version': '1.3.0',
            'storage_protocol': 'iSCSI',
            'volume_backend_name': 'stor',
            'free_capacity_gb': 'unknown',
            'total_capacity_gb': 241.49,
            'shared_targets': False,
            'QoS_support': True,
            'pools': [{
                'pool_name': 'default',
                'total_capacity_gb': 241.49,
                'free_capacity_gb': 'unknown',
                'provisioned_capacity_gb': 20
                'location_info': 'StorDriver:test:C91D523A-4AA3-42D4-88C9-E5D53FEEB5B4:cinder:default',
                'QoS_support': True,
                'multiattach': True,
                'backend_state': 'up',
                'thin_provisioning_support': True,
                'stor_id': '2F8C7589-3853-4E76-816D-A4FE1C2B9623',
                'fault_domain_level': 'server',
                'fault_domain_count': 3,
                'path_quota_used_gb': 89.498882,
                'path_quota_total_gb': 89.498882,
                'path_capacity_total_gb': 89.498882,
                'path_capacity_used_gb': 216.498882,
                'max_over_subscription_ratio': 20.0,
                'cluster_license_max_local_capacity_gb': 'unknown',
                'snapshot_used_size_gb': 20
            }],
            'diskpaths': [{
                'diskpath_name': 'hblock_1:/mnt/storage01',
                'diskpath_fullname': 'root:room01:rack01:hblock_1:/mnt/storage01',
                'server': 'hblock_1',
                'pool': 'default',
                'path_capacity_total_gb': 241.498882,
                'path_capacity_used_gb': 216.498882,
                'path_quota_total_gb': 241.498882,
                'path_quota_used_gb': 216.498882,
                'health_status': 'Healthy',
                'health_detail': 'DiskUsageExceeds90%'
            },
            {   
                'diskpath_name': 'hblock_1:/mnt/storage02',
                'diskpath_fullname': 'root:room01:rack01:hblock_1:/mnt/storage02',
                'server': 'hblock_1', 
                'pool': 'default',
                'path_capacity_total_gb': 241.498882,
                'path_capacity_used_gb': 216.498882,
                'path_quota_total_gb': 241.498882,
                'path_quota_used_gb': 216.498882,
                'health_status': 'Healthy',
                'health_detail': 'SpaceLeftLessThan1GiB'
            }]
        }
        """
        data, single_pool = self._update_stats_init()

        max_sessions = self.configuration.safe_get("max_sessions")
        if len(max_sessions) > 0 and int(max_sessions) > 1:
            single_pool["multiattach"] = True
        enable_report_disk_detail = self.configuration.safe_get(
            "enable_report_stor_capabilities_detail"
        ).lower()
        stor_version = CacheManager.get_stor_version(self.configuration)
        stor_type = CacheManager.get_stor_type(self.configuration)
        stor_name = CacheManager.get_stor_name(self.configuration)
        stor_id = CacheManager.get_stor_id(self.configuration)

        try:
            qosSupport = (
                    compare_versions(stor_version, DriverUtil.QOS_MIN_STOR_VERSION) >= 0
            )
            data["QoS_support"] = qosSupport
            single_pool.update(dict(QoS_support=qosSupport))

            self._update_stats_license(single_pool)

            if compare_versions(stor_version, "3.7.0alpha0") < 0:
                LOG.info("STOR_LOG stor_version is: %s", stor_version)
            elif stor_type == "Cluster":
                self._update_stats_cluster(
                    data,
                    single_pool,
                    stor_id,
                    stor_name,
                    stor_version,
                    enable_report_disk_detail,
                )
            else:
                self._update_stats_single(
                    data,
                    single_pool,
                    stor_id,
                    stor_name,
                    stor_version,
                    enable_report_disk_detail,
                )
        except Exception as e:
            LOG.error("STOR_LOG Update volume stats error for {e}".format(e=repr(e)))

        data["pools"].append(single_pool)
        self._stats = data
        LOG.debug("STOR_LOG Update volume stats : %(stats)s.", {"stats": self._stats})

    def _update_stats_init(self):
        data = {}
        backend_name = self.configuration.safe_get("volume_backend_name")
        data["vendor_name"] = self.VENDOR
        data["driver_version"] = self.VERSION
        data["storage_protocol"] = self.PROTOCOL
        data["volume_backend_name"] = backend_name
        data["free_capacity_gb"] = "unknown"
        data["total_capacity_gb"] = "unknown"
        data["pools"] = []
        data["shared_targets"] = False
        data["diskpaths"] = []

        single_pool = {}
        single_pool.update(
            dict(
                pool_name="unknown",
                total_capacity_gb="unknown",
                free_capacity_gb="unknown",
                provisioned_capacity_gb="unknown",
                location_info="unknown",
                QoS_support=False,
                multiattach=False,
                backend_state="unknown",
                thin_provisioning_support=True,
                max_over_subscription_ratio=self.configuration.safe_get(
                    "max_over_subscription_ratio"
                ),
                stor_id="unknown",
                fault_domain_level="unknown",
                fault_domain_count="unknown",
                path_quota_used_gb="unknown",
                path_quota_total_gb="unknown",
                path_capacity_total_gb="unknown",
                path_capacity_used_gb="unknown",
                cluster_license_max_local_capacity_gb="unknown",
                snapshot_used_size_gb="unknown",
            )
        )
        return data, single_pool

    def _update_stats_license(self, single_pool):
        request = api.GetSystemInfo(self.configuration)
        system_info = request.do_request()
        if "trialStatus" not in system_info:
            return
        if "Trial" == system_info["trialStatus"]:
            single_pool.update(dict(cluster_license_max_local_capacity_gb="unknown"))
        elif "NonTrialVersion" == system_info["trialStatus"]:
            # query license
            request = api.QueryLicenseRequest(None, self.configuration)
            result = request.do_request()
            single_pool["cluster_license_max_local_capacity_gb"] = 0
            if "licenses" not in result:
                return
            for item in result["licenses"]:
                if "status" in item and item["status"] == "Effective":
                    single_pool["cluster_license_max_local_capacity_gb"] = (
                            item.get("maximumLocalCapacity", 0) * 1024
                    )
        elif "TrialExpired" == system_info["trialStatus"]:
            single_pool["cluster_license_max_local_capacity_gb"] = 0

    def _update_stats_cluster(
            self,
            data,
            single_pool,
            stor_id,
            stor_name,
            stor_version,
            enable_report_disk_detail,
    ):
        pool_name = "default"
        if len(self.configuration.pool) != 0:
            pool_name = self.configuration.pool
        single_pool.update(dict(pool_name=pool_name, stor_id=stor_id))
        # query storage pool
        request = api.QueryStoragePoolRequest(pool_name, self.configuration)
        storagepool_info = request.do_request()
        single_pool.update(
            dict(
                location_info="StorDriver:"
                              + stor_name
                              + ":"
                              + stor_id
                              + ":cinder:"
                              + pool_name
            )
        )

        self._update_stats_capacity(
            storagepool_info, data, single_pool, stor_version, pool_name
        )

        if compare_versions(stor_version, "3.10.0alpha0") >= 0:
            single_pool["snapshot_used_size_gb"] = self.bytes_to_gb_6decimal(
                self._get_total_snapshots_size()
            )

        single_pool.update(
            dict(
                backend_state="up",
                fault_domain_level=storagepool_info.get("faultDomain", "unknown"),
            )
        )
        single_pool["fault_domain_count"] = (
            len(storagepool_info["topology"])
            if "topology" in storagepool_info
            else "unknown"
        )

        self._update_stats_path(
            data,
            single_pool,
            storagepool_info,
            stor_version,
            pool_name,
            enable_report_disk_detail,
        )

    def _get_lun_total_capacity_gb_old(self, pool_name):
        request = api.QueryVolumeRequest(None, self.configuration)
        lun_infos = request.do_request(print_response_log=False)
        lun_total_capacity_gb = 0
        if "luns" not in lun_infos or len(lun_infos["luns"]) <= 0:
            return lun_total_capacity_gb
        for lun in lun_infos["luns"]:
            if "config" not in lun:
                return lun_total_capacity_gb
            if "pool" not in lun["config"]:
                return lun_total_capacity_gb
            if lun["config"]["pool"] == pool_name and "capacity" in lun:
                lun_capacity = lun["capacity"]
                lun_total_capacity_gb += lun_capacity
        return lun_total_capacity_gb

    def _get_lun_total_capacity_gb(self, stor_version, pool_name):
        lun_filter_pool_support = (
                compare_versions(stor_version, DriverUtil.LUN_FILTER_POOL_VERSION) >= 0
        )
        if not lun_filter_pool_support:
            lun_total_capacity_gb = self._get_lun_total_capacity_gb_old(pool_name)
        else:
            list_lun = api.QueryVolumeListRequest(self.configuration, pool=pool_name)
            lun_infos = list_lun.do_request(print_response_log=False)
            lun_total_capacity_gb = sum(
                lun.get("capacity", 0) for lun in lun_infos.get("luns", [])
            )
        return lun_total_capacity_gb

    def _update_stats_capacity(
            self, storagepool_info, data, single_pool, stor_version, pool_name
    ):
        total_capacity = storagepool_info.get("totalCapacity", 0)
        lun_total_capacity_gb = self._get_lun_total_capacity_gb(stor_version, pool_name)

        if len(self.configuration.local_storage_class) != 0:
            local_storage_class = self.configuration.local_storage_class
            isEC, n, m = self._parse_redundancy_scheme(local_storage_class)
            if isEC:
                total_capacity_lun = total_capacity * n / (n + m)
            else:
                total_capacity_lun = total_capacity / n
        else:
            total_capacity_lun = total_capacity * 2 / (2 + 1)

        data["total_capacity_gb"] = round(total_capacity_lun / (1024 ** 3), 2)

        single_pool.update(
            dict(
                total_capacity_gb=data["total_capacity_gb"],
                provisioned_capacity_gb=lun_total_capacity_gb,
            )
        )

    def _update_stats_path(
            self,
            data,
            single_pool,
            storagepool_info,
            stor_version,
            pool_name,
            enable_report_disk_detail,
    ):
        if enable_report_disk_detail == "true":
            data["diskpaths"] = []
        if "topology" not in storagepool_info:
            return
        disk_paths = []
        for node in storagepool_info["topology"]:
            disk_paths.extend(self.find_path_nodes(node))
        total_quota_support = (
                compare_versions(stor_version, DriverUtil.TOTAL_QUOTA_MIN_STOR_VERSION) >= 0
        )
        all_quota_used = 0
        all_quota_total = 0
        for disk_path in disk_paths:
            if not total_quota_support:
                all_quota_total, all_quota_used = self._get_quota_total_and_used(
                    disk_path
                )
            self._update_stats_per_path(
                enable_report_disk_detail, disk_path, data, pool_name
            )

        self._update_stats_total_path(
            storagepool_info,
            single_pool,
            total_quota_support,
            all_quota_total,
            all_quota_used,
        )

    def _update_stats_total_path(
            self,
            storagepool_info,
            single_pool,
            total_quota_support,
            all_quota_total,
            all_quota_used,
    ):
        single_pool["path_capacity_total_gb"] = (
            self.bytes_to_gb_6decimal(storagepool_info["totalCapacity"])
            if "totalCapacity" in storagepool_info
            else "unknown"
        )
        single_pool["path_capacity_used_gb"] = (
            self.bytes_to_gb_6decimal(storagepool_info["usedCapacity"])
            if "usedCapacity" in storagepool_info
            else "unknown"
        )
        if total_quota_support:
            single_pool["path_quota_total_gb"] = (
                self.bytes_to_gb_6decimal(storagepool_info["capacityQuota"])
                if "capacityQuota" in storagepool_info
                else "unknown"
            )
            single_pool["path_quota_used_gb"] = (
                self.bytes_to_gb_6decimal(storagepool_info["usedCapacityQuota"])
                if "usedCapacityQuota" in storagepool_info
                else "unknown"
            )
        else:
            single_pool["path_quota_total_gb"] = (
                self.bytes_to_gb_6decimal(all_quota_total)
                if all_quota_total != -1
                else "unknown"
            )
            single_pool["path_quota_used_gb"] = (
                self.bytes_to_gb_6decimal(all_quota_used)
                if all_quota_used != -1
                else "unknown"
            )

    def _update_stats_per_path(
            self, enable_report_disk_detail, disk_path, data, pool_name
    ):
        if enable_report_disk_detail == "true":
            disk = {}
            disk.update(
                dict(
                    diskpath_fullname=disk_path.get("fullname", "unknown"),
                    server=disk_path.get("serverId", "unknown"),
                    pool=pool_name,
                    health_status=disk_path.get("healthStatus", "unknown"),
                    health_detail=disk_path.get("healthDetail", "unknown"),
                )
            )
            disk["diskpath_name"] = (
                disk_path["serverId"] + ":" + disk_path["name"]
                if "serverId" in disk_path and "name" in disk_path
                else "unknown"
            )
            disk["path_capacity_total_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["totalCapacity"])
                if "totalCapacity" in disk_path
                else "unknown"
            )
            disk["path_capacity_used_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["usedCapacity"])
                if "usedCapacity" in disk_path
                else "unknown"
            )
            disk["path_quota_total_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["capacityQuota"])
                if "capacityQuota" in disk_path and disk_path["capacityQuota"] != -1
                else disk["path_capacity_total_gb"]
            )
            disk["path_quota_used_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["usedCapacityQuota"])
                if "usedCapacityQuota" in disk_path
                else "unknown"
            )
            data["diskpaths"].append(disk)

    def _get_quota_total_and_used(self, disk_path):
        all_quota_total = 0
        all_quota_used = 0
        if all_quota_total != -1:
            if "capacityQuota" in disk_path and disk_path["capacityQuota"] >= 0:
                all_quota_total += disk_path["capacityQuota"]
            elif "totalCapacity" in disk_path and disk_path["totalCapacity"] >= 0:
                all_quota_total += disk_path["totalCapacity"]
            else:
                all_quota_total = -1
        if all_quota_used != -1:
            if "usedCapacityQuota" in disk_path and disk_path["usedCapacityQuota"] >= 0:
                all_quota_used += disk_path["usedCapacityQuota"]
            else:
                all_quota_used = -1
        return all_quota_total, all_quota_used

    def _update_stats_single(
            self,
            data,
            single_pool,
            stor_id,
            stor_name,
            stor_version,
            enable_report_disk_detail,
    ):
        single_pool.update(dict(stor_id=stor_id, multiattach=False))
        request = api.QueryServerRequest("hblock_1", self.configuration)
        server_info = request.do_request()
        path = ""
        if len(self.configuration.stor_path) != 0:
            path = self.configuration.stor_path
        elif "defaultPath" in server_info:
            path = server_info["defaultPath"]
        single_pool.update(
            dict(
                location_info="StorDriver:"
                              + stor_name
                              + ":"
                              + stor_id
                              + ":cinder:"
                              + path
            )
        )
        lun_total_capacity_gb = self._get_single_lun_total_capacity_gb(
            stor_version, path
        )
        single_pool.update(dict(provisioned_capacity_gb=lun_total_capacity_gb))
        self._update_stats_single_path(
            data, single_pool, server_info, enable_report_disk_detail, path
        )

    def _get_single_lun_total_capacity_gb_old(self, path):
        request = api.QueryVolumeRequest(None, self.configuration)
        lun_infos = request.do_request(print_response_log=False)
        lun_total_capacity_gb = 0
        if "luns" not in lun_infos or len(lun_infos["luns"]) <= 0:
            return lun_total_capacity_gb
        for lun in lun_infos["luns"]:
            if "config" not in lun:
                return lun_total_capacity_gb
            if "path" not in lun["config"]:
                return lun_total_capacity_gb
            if lun["config"]["path"] == path and "capacity" in lun:
                lun_capacity = lun["capacity"]
                lun_total_capacity_gb += lun_capacity

    def _get_single_lun_total_capacity_gb(self, stor_version, path):
        lun_filter_path_support = (
                compare_versions(stor_version, DriverUtil.LUN_FILTER_POOL_VERSION) >= 0
        )
        if not lun_filter_path_support:
            lun_total_capacity_gb = self._get_single_lun_total_capacity_gb_old(path)
        else:
            list_lun = api.QueryVolumeListRequest(self.configuration, path=path)
            lun_infos = list_lun.do_request(print_response_log=False)
            lun_total_capacity_gb = sum(
                lun.get("capacity", 0) for lun in lun_infos.get("luns", [])
            )
        return lun_total_capacity_gb

    def _update_stats_single_per_path(
            self, disk_path, server_info, enable_report_disk_detail, data
    ):
        if enable_report_disk_detail == "true":
            disk = {}
            disk.update(
                dict(
                    diskpath_fullname=disk_path.get("path", "unknown"),
                    server=server_info.get("serverId", "unknown"),
                    health_status=disk_path.get("healthStatus", "unknown"),
                    health_detail=disk_path.get("healthDetail", "unknown"),
                )
            )
            disk["diskpath_name"] = (
                server_info["serverId"] + ":" + disk_path["path"]
                if "serverId" in server_info and "path" in disk_path
                else "unknown"
            )
            disk["path_capacity_total_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["totalCapacity"])
                if "totalCapacity" in disk_path
                else "unknown"
            )
            disk["path_capacity_used_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["usedCapacity"])
                if "usedCapacity" in disk_path
                else "unknown"
            )
            disk["path_quota_total_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["capacityQuota"])
                if "capacityQuota" in disk_path and disk_path["capacityQuota"] != -1
                else disk["path_capacity_total_gb"]
            )
            disk["path_quota_used_gb"] = (
                self.bytes_to_gb_6decimal(disk_path["usedCapacityQuota"])
                if "usedCapacityQuota" in disk_path
                else "unknown"
            )
            data["diskpaths"].append(disk)

    def _update_stats_single_path(
            self, data, single_pool, server_info, enable_report_disk_detail, path
    ):
        if enable_report_disk_detail == "true":
            data["disk paths"] = []
        lun_total_capacity = 0
        all_capacity_total = 0
        all_capacity_used = 0
        all_quota_total = 0
        all_quota_used = 0
        if "diskPaths" not in server_info:
            return

        for disk_path in server_info["diskPaths"]:
            if "path" in disk_path and path == disk_path["path"]:
                if "capacityQuota" in disk_path:
                    lun_total_capacity = disk_path["capacityQuota"]
                elif "totalCapacity" in disk_path:
                    lun_total_capacity = disk_path["totalCapacity"]
            if all_capacity_total != -1:
                if "totalCapacity" in disk_path and disk_path["totalCapacity"] >= 0:
                    all_capacity_total += disk_path["totalCapacity"]
                else:
                    all_capacity_total = -1
            if all_capacity_used != -1:
                if "usedCapacity" in disk_path and disk_path["usedCapacity"] >= 0:
                    all_capacity_used += disk_path["usedCapacity"]
                else:
                    all_capacity_used = -1
            if all_quota_total != -1:
                if "capacityQuota" in disk_path and disk_path["capacityQuota"] >= 0:
                    all_quota_total += disk_path["capacityQuota"]
                elif "totalCapacity" in disk_path:
                    all_quota_total += disk_path["totalCapacity"]
                else:
                    all_quota_total = -1

            if all_quota_used != -1:
                if (
                        "usedCapacityQuota" in disk_path
                        and disk_path["usedCapacityQuota"] >= 0
                ):
                    all_quota_used += disk_path["usedCapacityQuota"]
                else:
                    all_quota_used = -1
            self._update_stats_single_per_path(
                disk_path, server_info, enable_report_disk_detail, data
            )

        data["total_capacity_gb"] = round(lun_total_capacity / (1024 ** 3), 2)
        single_pool.update(
            dict(total_capacity_gb=data["total_capacity_gb"], backend_state="up")
        )
        single_pool["path_capacity_total_gb"] = (
            self.bytes_to_gb_6decimal(all_capacity_total)
            if all_capacity_total != -1
            else "unknown"
        )
        single_pool["path_capacity_used_gb"] = (
            self.bytes_to_gb_6decimal(all_capacity_used)
            if all_capacity_used != -1
            else "unknown"
        )
        single_pool["path_quota_total_gb"] = (
            self.bytes_to_gb_6decimal(all_quota_total)
            if all_quota_total != -1
            else "unknown"
        )
        single_pool["path_quota_used_gb"] = (
            self.bytes_to_gb_6decimal(all_quota_used)
            if all_quota_used != -1
            else "unknown"
        )

    def bytes_to_gb_6decimal(self, bytes_value):
        gb = float(bytes_value) / (1024 ** 3)
        return "{0:.6f}".format(gb)

    def find_path_nodes(self, node):
        result = []
        if isinstance(node, dict) and node.get("type") == "path":
            result.append(node)
            return result

        if isinstance(node, dict) and "childNodes" in node:
            for child in node["childNodes"]:
                result.extend(self.find_path_nodes(child))
        return result

    def _get_total_snapshots_size(self):

        pool = (
            self.configuration.pool.strip()
            if hasattr(self.configuration, "pool") and self.configuration.pool.strip()
            else "default"
        )

        list_lun = api.QueryVolumeListRequest(self.configuration, pool=pool)
        result = list_lun.do_request(print_response_log=False)
        total_size = 0
        if "luns" in result and len(result["luns"]) > 0:
            for lun in result["luns"]:
                if (
                        "snapshots" in lun
                        and "snapshotSize" in lun["snapshots"]
                        and lun["snapshots"]["snapshotSize"] is not None
                ):
                    try:
                        total_size += int(lun["snapshots"]["snapshotSize"])
                    except Exception as e:
                        LOG.error(
                            "STOR_LOG Failed to convert 'snapshotSize' {snapshotSize} to int. Pool is {pool}. {e}".format(
                                e=repr(e),
                                pool=pool,
                                snapshotSize=lun["snapshots"]["snapshotSize"],
                            )
                        )
                        raise
        return total_size

    def _parse_redundancy_scheme(self, scheme_str):
        normalized = scheme_str.lower().strip()
        ec_pattern = r"ec\s*(\d+)\s*[+]\s*(\d+)"
        ec_match = re.match(ec_pattern, normalized)
        if ec_match:
            n = int(ec_match.group(1))
            m = int(ec_match.group(2))
            return True, n, m
        copy_pattern = r"(\d+)\s*-?\s*copy"
        copy_match = re.match(copy_pattern, normalized)
        if copy_match:
            k = int(copy_match.group(1))
            return False, k, 0
        if normalized == "single-copy":
            return False, 1, 0

    @trace_run_time
    def get_volume_stats(self, refresh=False):
        """
        Get volume stats.
        :param refresh: refresh flag
        :return: volume status. type: dict

        If we haven't gotten stats yet or 'refresh' is True,
        run update the stats first.
        """

        if not self._stats or refresh:
            self._update_volume_stats()
        return self._stats
