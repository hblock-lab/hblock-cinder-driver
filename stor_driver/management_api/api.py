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

import requests
import json

from .util import APIUtil
from .model import APIModel
from .url_manager import UrlManager

from oslo_log import log as logging
from cinder import exception

try:
    from urllib.parse import quote  # Python 3
except ImportError:
    from urllib import quote  # Python 2

LOG = logging.getLogger(__name__)


class Request(object):

    SNAPSHOT_RECLAIM_POLICY_DELETE = "Delete"
    SNAPSHOT_RECLAIM_POLICY_RETAIN = "Retain"

    sign_version = ""

    """
    Http request base Request class.
    """

    def __init__(self, configuration):
        """
        initialization
        :param configuration: driver config
        """
        self._configuration = configuration

    def build_url(
        self, resource_type, name=None, child_cmd=None, param=None, scop=None
    ):
        """
        Build a url for http request.
        :param resource_type: resource type
        :param name: resource name
        :param child_cmd: resource chil cmd
        :param param: http url param
        :return: url. type: string
        """
        return APIUtil.build_url(
            resource_type, name=name, child_cmd=child_cmd, param=param, scop=scop
        )

    def make_headers(self, sign_version):
        """
        Make headers for http request.
        :return: headers for http request. type: dict
        """
        return APIUtil.make_headers(self._configuration, sign_version)

    def send_request(
        self,
        method,
        url,
        http_body=None,
        http_body_for_log=None,
        print_response_log=True,
    ):
        """
        Send a http request
        :param method: http method
        :param url: http url
        :param http_body: http body
        :return:
        """
        if Request.sign_version == "":
            get_version_url = self.build_url(
                APIUtil.RESOURCE_TYPE_VERSION, scop=APIUtil.RESOURCE_SCOP_SYSTEN
            )
            try:
                self.send_api("get", get_version_url, "v2")
                Request.sign_version = "v2"
                LOG.info(
                    "STOR_LOG set sign_version {sign_version}".format(
                        sign_version=Request.sign_version
                    )
                )
            except exception.VolumeDriverException as e:
                if "SignatureDoesNotMatch" in e.msg:
                    self.send_api("get", get_version_url, "v1")
                    Request.sign_version = "v1"
                    LOG.info(
                        "STOR_LOG set sign_version {sign_version}".format(
                            sign_version=Request.sign_version
                        )
                    )
                else:
                    raise
        return self.send_api(
            method,
            url,
            Request.sign_version,
            http_body,
            http_body_for_log,
            print_response_log=print_response_log,
        )

    def send_api(
        self,
        method,
        url,
        sign_version,
        http_body=None,
        http_body_for_log=None,
        print_response_log=True,
    ):
        urls_size = UrlManager.get_instance(self._configuration).get_size()
        for idx in range(urls_size):
            response = self._send_api_with_url(
                urls_size,
                idx,
                method,
                url,
                sign_version,
                http_body,
                http_body_for_log,
                print_response_log,
            )
            if response is not None:
                return response

    def _send_api_with_url(
        self,
        urls_size,
        idx,
        method,
        url,
        sign_version,
        http_body=None,
        http_body_for_log=None,
        print_response_log=True,
    ):
        url_stor = UrlManager.get_instance(self._configuration).get_url()
        headers = self.make_headers(sign_version)
        full_url = url_stor.get_address().rstrip("/") + url
        try:
            resp = getattr(requests, method)(
                url=full_url,
                headers=headers,
                data=http_body,
                verify=False,
                timeout=(30, 180),
            )
            msg = {
                "method": method,
                "url": full_url,
                "resp_code": resp.status_code,
                "resp_content": resp.text,
                "request_body": http_body,
            }
            if http_body_for_log is not None:
                msg["request_body"] = http_body_for_log
            msg_str = json.dumps(msg, sort_keys=True)
            if print_response_log:
                LOG.info(
                    "STOR_LOG Show the resp of send request: {msg}".format(msg=msg_str)
                )
            if resp.status_code < 200 or resp.status_code >= 300:
                raise exception.VolumeDriverException(message=msg_str)
            else:
                if len(resp.text) > 0:
                    response_data = resp.json()
                    response = response_data["data"]
                else:
                    response = None
        except exception.VolumeDriverException:
            raise
        except requests.exceptions.ReadTimeout:
            raise
        except Exception as e:
            msg = "Get exception when sending request. Method: {method}, URL: {url}, err:{err}. Retry cnt is {idx}".format(
                method=method, url=full_url, err=repr(e), idx=idx
            )
            LOG.warn("STOR_LOG {msg}".format(msg=msg))
            url_stor.fail()
            if idx == urls_size - 1:
                raise exception.VolumeDriverException(message=msg)
            else:
                return None
        url_stor.success()
        return response


class GetSystemVersion(Request):
    """
    Get System Version
    """

    def __init__(self, configuration):
        super(GetSystemVersion, self).__init__(configuration)

    def do_request(self):
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_VERSION, scop=APIUtil.RESOURCE_SCOP_SYSTEN
        )
        return self.send_request("get", url)


class GetSystemInfo(Request):
    """
    Get System info
    """

    def __init__(self, configuration):
        super(GetSystemInfo, self).__init__(configuration)

    def do_request(self):
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_INFO, scop=APIUtil.RESOURCE_SCOP_SYSTEN
        )
        return self.send_request("get", url)


class CreateVolumeRequest(Request):
    """
    Create volume request class.
    """

    def __init__(
        self,
        target_name,
        lun_name,
        capacity,
        server_ids,
        version,
        type,
        qos_config,
        configuration,
    ):
        """
        initialization
        :param target_name: name of target
        :param lun_name: name of lun
        :param capacity: capacity of volume
        :param server_ids: server ids to set serverAffinity
        :param version: system version
        :param type: system type: Cluster or Stand-alone
        :param configuration: driver config
        """
        super(CreateVolumeRequest, self).__init__(configuration)
        self._lun_name = lun_name
        self._target_name = target_name
        self._capacity = capacity
        self._server_ids = server_ids
        self._version = version
        self._type = type
        self._qos_config = qos_config

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_LUN)
        body = APIModel.build_create_volume_request_body(
            self._configuration,
            self._target_name,
            self._lun_name,
            self._capacity,
            self._server_ids,
            self._version,
            self._type,
            self._qos_config,
        )
        body_dict = json.loads(body)
        if "cloud" in body_dict and "secretKey" in body_dict["cloud"]:
            body_dict["cloud"]["secretKey"] = "--"
        return self.send_request(
            "post", url, http_body=body, http_body_for_log=json.dumps(body_dict)
        )


class SetVolumeRequest(Request):
    """
    Set volume request class.
    """

    def __init__(self, lun_name, reclaim_policy, configuration):
        """
        initialization

        :param lun_name: name of lun
        :param reclaim_policy: name of target
        """
        super(SetVolumeRequest, self).__init__(configuration)
        self._lun_name = lun_name
        self._reclaim_policy = reclaim_policy

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_LUN, self._lun_name)
        param = {
            "lunName": self._lun_name,
            "config": {"reclaimPolicy": self._reclaim_policy},
        }
        return self.send_request("put", url, http_body=json.dumps(param))


class TuneVolumeRequest(Request):
    """
    Tune volume request class.
    """

    def __init__(self, lun_name, configuration):
        """
        initialization
        :param lun_name: name of lun
        :param configuration: driver config
        """
        super(TuneVolumeRequest, self).__init__(configuration)
        self._lun_name = lun_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        param = {
            "lunNames": [self._lun_name],
            "redundancyOverlap": self._configuration.redundancy_overlap,
        }
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_TUNE, "lun", scop=APIUtil.RESOURCE_SCOP_SYSTEN
        )
        return self.send_request("put", url, http_body=json.dumps(param))


class DisableVolumeRequest(Request):
    """
    Disable volume request class.
    """

    def __init__(self, lun_name, configuration):
        """
        initialization
        :param lun_name: name of lun
        :param configuration: driver config
        """
        super(DisableVolumeRequest, self).__init__(configuration)
        self._lun_name = lun_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_LUN, self._lun_name, child_cmd="disable"
        )
        return self.send_request("put", url)


class DeleteVolumeRequest(Request):
    """
    Delete volume request class.
    """

    def __init__(self, lun_name, configuration, force="false"):
        """
        initialization
        :param lun_name: name of lun
        :param configuration: driver config
        """
        super(DeleteVolumeRequest, self).__init__(configuration)
        self._lun_name = lun_name
        self._force = force

    def do_request(self):
        """
        Do http request.
        :return:
        """
        param = {"deleteCloudData": "true", "force": self._force}
        if (
            hasattr(self._configuration, "delete_cloud_data")
            and len(self._configuration.delete_cloud_data) != 0
        ):
            param = {"deleteCloudData": self._configuration.delete_cloud_data.lower()}
        url = self.build_url(APIUtil.RESOURCE_TYPE_LUN, self._lun_name, param=param)
        return self.send_request("delete", url)


class QueryVolumeRequest(Request):
    """
    Query volume requet class.
    """

    def __init__(self, lun_name, configuration):
        """
        initialization
        :param lun_name: name of lun
        :param configuration: driver config
        """
        super(QueryVolumeRequest, self).__init__(configuration)
        self._lun_name = lun_name

    def do_request(self, print_response_log=True):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_LUN, self._lun_name)
        return self.send_request("get", url, print_response_log=print_response_log)


class QueryVolumeListRequest(Request):
    """
    Query snapshot request class.
    """

    def __init__(self, configuration, pool=None, path=None):
        """
        initialization
        :param snapshot_name: name of snapshot
        :param configuration: driver config
        """
        super(QueryVolumeListRequest, self).__init__(configuration)
        self._pool = str(pool) if pool is not None else ""
        self._path = str(path) if path is not None else ""

    def do_request(self, print_response_log=True):
        """
        Do http request.
        :return:
        """
        if self._pool.strip():
            params = {"filter": quote("pool::{pool}".format(pool=self._pool.strip()))}
        elif self._path.strip():
            params = {"filter": quote("path::{path}".format(path=self._path.strip()))}
        else:
            params = {}
        url = self.build_url(APIUtil.RESOURCE_TYPE_LUN, param=params)
        return self.send_request("get", url, print_response_log=print_response_log)


class QueryVolumeQosRequest(Request):
    """
    Query volume requet class.
    """

    def __init__(self, lun_name, configuration):
        """
        initialization
        :param lun_name: name of lun
        :param configuration: driver config
        """
        super(QueryVolumeQosRequest, self).__init__(configuration)
        self._lun_name = lun_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_LUN, "{lun}/qos".format(lun=self._lun_name)
        )
        return self.send_request("get", url)


class QueryStoragePoolRequest(Request):
    """
    Query storage pool
    """

    def __init__(self, storagepool_name, configuration):
        """
        initialization
        :param storagepool_name: name of storage_pool
        :param configuration: driver config
        """
        super(QueryStoragePoolRequest, self).__init__(configuration)
        self.storagepool_name = storagepool_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_STORAGEPOOL,
            self.storagepool_name,
            scop=APIUtil.RESOURCE_SCOP_SYSTEN,
        )
        return self.send_request("get", url)


class QueryLicenseRequest(Request):
    """
    Query license
    """

    def __init__(self, status, configuration):
        """
        initialization
        :param configuration: driver config
        """
        super(QueryLicenseRequest, self).__init__(configuration)
        self._status = status

    def do_request(self):
        """
        Do http request.
        :return:
        """
        params = (
            {"filter": quote("status::{status}".format(status=self._status))}
            if self._status
            else None
        )
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_LICENSE,
            param=params,
            scop=APIUtil.RESOURCE_SCOP_SYSTEN,
        )
        return self.send_request("get", url)


class QueryServerRequest(Request):
    """
    Query server
    """

    def __init__(self, server_name, configuration):
        """
        initialization
        :param server_name: name of
        :param configuration: driver config
        """
        super(QueryServerRequest, self).__init__(configuration)
        self.server_name = server_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_SERVER,
            self.server_name,
            scop=APIUtil.RESOURCE_SCOP_SYSTEN,
        )
        return self.send_request("get", url)


class ExpandVolumeRequest(Request):
    """
    Expand volume request class.
    """

    def __init__(self, lun_name, new_capacity, configuration):
        """
        initialization
        :param lun_name: name of lun
        :param new_capacity: capacity of volume
        :param configuration: driver config
        """
        super(ExpandVolumeRequest, self).__init__(configuration)
        self._lun_name = lun_name
        self._new_capacity = new_capacity

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_LUN, self._lun_name, child_cmd="expand"
        )
        body = APIModel.build_expand_volume_request_body(self._new_capacity)
        return self.send_request("put", url, body)


class DeleteTargetRequest(Request):
    """
    Delete target request class.
    """

    def __init__(self, target_name, configuration):
        """
        initialization
        :param target_name: name of target
        :param configuration: driver config
        """
        super(DeleteTargetRequest, self).__init__(configuration)
        self._target_name = target_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_TARGET, self._target_name)
        return self.send_request("delete", url)


class SetTargetRequest(Request):
    """
    Det target request class.
    """

    def __init__(self, target_name, configuration):
        """
        initialization
        :param target_name: name of target
        :param configuration: driver config
        """
        super(SetTargetRequest, self).__init__(configuration)
        self._target_name = target_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_TARGET, self._target_name)
        body = APIModel.build_set_target_request_body(self._configuration)
        body_dict = json.loads(body)
        if "chap" in body_dict and "password" in body_dict["chap"]:
            body_dict["chap"]["password"] = "--"
        return self.send_request(
            "put", url, body, http_body_for_log=json.dumps(body_dict)
        )


class SetTargetReclaimPolicyRequest(Request):
    """
    Det target request class.
    """

    def __init__(self, target_name, reclaim_policy, configuration):
        """
        initialization
        :param target_name: name of target
        :param configuration: driver config
        """
        super(SetTargetReclaimPolicyRequest, self).__init__(configuration)
        self._target_name = target_name
        self._reclaim_policy = reclaim_policy

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_TARGET, self._target_name)
        body = {"reclaimPolicy": self._reclaim_policy, "targetName": self._target_name}
        body_dict = json.loads(body)
        return self.send_request("put", url, body, http_body=json.dumps(body_dict))


class QueryTargetRequest(Request):
    """
    Query Target request.
    """

    def __init__(self, target_name, configuration):
        """
        initialization
        :param target_name: name of target
        :param configuration: driver config
        """
        super(QueryTargetRequest, self).__init__(configuration)
        self._target_name = target_name

    def do_request(self):
        """
        Do http request
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_TARGET, self._target_name)
        return self.send_request("get", url)


class CreateTargetRequest(Request):
    """
    Create Target request.
    """

    def __init__(self, target_name, server_ids, configuration):
        """
        initialization
        :param target_name: name of target
        :param server_ids: server ids of target
        :param configuration: driver config
        """
        super(CreateTargetRequest, self).__init__(configuration)
        self._target_name = target_name
        self._server_ids = server_ids

    def do_request(self):
        """
        Do http request
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_TARGET)
        body, need_create_by_api = APIModel.build_create_target_request_body(
            self._configuration, self._target_name, self._server_ids
        )
        if not need_create_by_api:
            return
        body_dict = json.loads(body)
        if "chap" in body_dict and "password" in body_dict["chap"]:
            body_dict["chap"]["password"] = "--"
        return self.send_request(
            "post", url, http_body=body, http_body_for_log=json.dumps(body_dict)
        )


class CreateTargetForceRequest(Request):
    """
    Create Target request.
    """

    def __init__(self, target_name, server_ids, configuration):
        """
        initialization
        :param target_name: name of target
        :param server_ids: server ids of target
        :param configuration: driver config
        """
        super(CreateTargetForceRequest, self).__init__(configuration)
        self._target_name = target_name
        self._server_ids = server_ids

    def do_request(self):
        """
        Do http request
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_TARGET)
        body, _ = APIModel.build_create_target_request_body(
            self._configuration, self._target_name, self._server_ids
        )
        body_dict = json.loads(body)
        if "chap" in body_dict and "password" in body_dict["chap"]:
            body_dict["chap"]["password"] = "--"
        return self.send_request(
            "post", url, http_body=body, http_body_for_log=json.dumps(body_dict)
        )


class CreateSnapshotRequest(Request):
    """
    Create snapshot request class.
    """

    def __init__(self, snapshot_name, lun_name, reclaim_policy, configuration):
        """
        initialization
        :param snapshot_name: name of snapshot
        :param lun_name: name of lun
        :param configuration: driver config
        """
        super(CreateSnapshotRequest, self).__init__(configuration)
        self._snapshot_name = snapshot_name
        self._lun_name = lun_name
        self._reclaim_policy = reclaim_policy

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_SNAPSHOT)
        body = APIModel.build_snapshot_request_body(
            self._snapshot_name, self._lun_name, self._reclaim_policy
        )
        return self.send_request("post", url, http_body=body)


class DeleteSnapshotRequest(Request):
    """
    Delete snapshot request class.
    """

    def __init__(self, snapshot_name, configuration):
        """
        initialization
        :param snapshot_name: name of snapshot
        :param configuration: driver config
        """
        super(DeleteSnapshotRequest, self).__init__(configuration)
        self._snapshot_name = snapshot_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_SNAPSHOT, name=self._snapshot_name)
        return self.send_request("delete", url)


class QuerySnapshotRequest(Request):
    """
    Query snapshot request class.
    """

    def __init__(self, snapshot_name, configuration):
        """
        initialization
        :param snapshot_name: name of snapshot
        :param configuration: driver config
        """
        super(QuerySnapshotRequest, self).__init__(configuration)
        self._snapshot_name = snapshot_name

    def do_request(self, print_response_log=True):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_SNAPSHOT, name=self._snapshot_name)
        return self.send_request("get", url, print_response_log=print_response_log)


class SetSnapshotRequest(Request):
    """
    Set snapshot request class.
    """

    def __init__(self, snapshot_name, reclaim_policy, configuration):
        """
        initialization
        :param snapshot_name: name of snapshot
        :param configuration: driver config
        """
        super(SetSnapshotRequest, self).__init__(configuration)
        self._snapshot_name = snapshot_name
        self._reclaim_policy = reclaim_policy

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_SNAPSHOT, name=self._snapshot_name)
        d = {"snapshotName": self._snapshot_name, "reclaimPolicy": self._reclaim_policy}
        return self.send_request("put", url, http_body=json.dumps(d))


class RevertSnapshotRequest(Request):
    """
    Revert snapshot request class.
    """

    def __init__(self, snapshot_name, configuration):
        """
        initialization
        :param snapshot_name: name of snapshot
        :param configuration: driver config
        """
        super(RevertSnapshotRequest, self).__init__(configuration)
        self._snapshot_name = snapshot_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_SNAPSHOT,
            name=self._snapshot_name,
            child_cmd="rollback",
        )
        return self.send_request("put", url)


class CreateCloneLunRequest(Request):
    """
    Create clone lun request class.
    """

    def __init__(
        self,
        lun_name,
        target_name,
        size,
        snapshot_name,
        configuration,
        server_ids,
        version=None,
        type=None,
        qos_config=None,
        backup_config=None,
    ):
        """
        initialization
        :param lun_name: lun name of clone volume
        :param target_name: target name of clone volume
        :param size: size of clone volume
        :param configuration: driver config
        :param server_ids: server_ids
        :param version: system version
        :param type: system type
        :param backup_config: backup config
        """
        super(CreateCloneLunRequest, self).__init__(configuration)
        self._lun_name = lun_name
        self._target_name = target_name
        self._size = size
        self._snapshot_name = snapshot_name
        self._server_ids = server_ids
        self._version = version
        self._type = type
        self._backup_config = backup_config
        self._qos_config = qos_config

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(APIUtil.RESOURCE_TYPE_LUN, name="clone")
        # backup
        if self._backup_config is not None:
            if self._qos_config is not None:
                self._backup_config["qosPolicy"] = self._qos_config
            d = {
                "snapshotName": self._snapshot_name,
                "lunName": self._lun_name,
                "targetName": self._target_name,
                "config": self._backup_config,
            }
            if self._size:
                d["capacity"] = self._size
            body = json.dumps(d)
        else:
            body = APIModel.build_clone_volume_request_body(
                self._configuration,
                self._target_name,
                self._lun_name,
                self._size,
                self._snapshot_name,
                self._server_ids,
                self._version,
                self._type,
                self._qos_config,
            )
        return self.send_request("post", url, http_body=body)


class FlattenCloneLunRequest(Request):
    """
    Flatten clone lun request class.
    """

    def __init__(self, lun_name, configuration):
        """
        initialization
        :param lun_name: lun name of clone volume
        :param configuration: driver config
        """
        super(FlattenCloneLunRequest, self).__init__(configuration)
        self._lun_name = lun_name

    def do_request(self):
        """
        Do http request.
        :return:
        """
        url = self.build_url(
            APIUtil.RESOURCE_TYPE_LUN, name=self._lun_name, child_cmd="flatten"
        )
        return self.send_request("put", url)
