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

import datetime
from .auth import Auth
import re
from oslo_log import log as logging

LOG = logging.getLogger(__name__)
from cinder import exception

GMT_FORMAT = "%a, %d %b %Y %H:%M:%S GMT"


class APIUtil(object):
    """
    API moudle util class.
    """

    REST_V = "rest/v1"
    RESOURCE_SCOP = "block"
    RESOURCE_SCOP_SYSTEN = "system"

    RESOURCE_TYPE_TARGET = "target"
    RESOURCE_TYPE_LUN = "lun"
    RESOURCE_TYPE_QOS = "qos"
    RESOURCE_TYPE_SNAPSHOT = "snapshot"
    RESOURCE_TYPE_TUNE = "tune"
    RESOURCE_TYPE_STORAGEPOOL = "storagepool"
    RESOURCE_TYPE_VERSION = "version"
    RESOURCE_TYPE_INFO = "info"
    RESOURCE_TYPE_SERVER = "server"
    RESOURCE_TYPE_LICENSE = "license"

    @classmethod
    def gmt_time(cls):
        """
        Get now Gmt time.
        :return: time. type: string
        """
        a = datetime.datetime.utcnow().strftime(GMT_FORMAT)
        return a

    @staticmethod
    def build_url(resource_type, name=None, child_cmd=None, param=None, scop=None):
        """
        Build a url for http request.
        :param resource_type:
        :param name: name of resource
        :param child_cmd: child cmd for the resource
        :param param: param of http url.
        :return: url. type: string
        """
        if scop is None:
            scop = APIUtil.RESOURCE_SCOP
        if child_cmd is not None and name is not None:
            url = "/{ver}/{scop}/{type}/{name}/{cmd}".format(
                ver=APIUtil.REST_V,
                scop=scop,
                type=resource_type,
                name=name,
                cmd=child_cmd,
            )
        elif name is not None:
            url = "/{ver}/{scop}/{type}/{name}".format(
                ver=APIUtil.REST_V, scop=scop, type=resource_type, name=name
            )
        else:
            url = "/{ver}/{scop}/{type}".format(
                ver=APIUtil.REST_V, scop=scop, type=resource_type
            )

        if param is not None:
            url += "?"
            for k, v in param.items():
                url = "{url}{k}={v}&".format(url=url, k=k, v=v)
            url = url[:-1]

        return url

    @staticmethod
    def make_headers(conf, sign_version):
        """
        Make headers for http request.
        :param conf:
        :return: http headers. type: dict
        """
        date = APIUtil.gmt_time()
        auth = Auth.make_auth(
            date,
            conf.stor_api_user,
            conf.stor_api_password,
            conf.stor_provider,
            sign_version,
        )
        headers = {"Authorization": auth, "Date": date}
        return headers


def parse_version(version):
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:(alpha|beta|rc)(\d+)?)?$", version)
    if not match:
        msg = "Get exception when parse version {version}.".format(version=version)
        LOG.error("STOR_LOG {msg}".format(msg=msg))
        raise exception.VolumeDriverException(message=msg)
    major = int(match.group(1) or 0)
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    stage = match.group(4) or ""
    stage_num = int(match.group(5) or 0)
    return [major, minor, patch, stage, stage_num]


def compare_parts(part1, part2):
    # alpha < beta < rc < ''
    stage_order = {"": 3, "rc": 2, "beta": 1, "alpha": 0}
    if part1 == part2:
        return 0
    if isinstance(part1, int) and isinstance(part2, int):
        return (part1 > part2) - (part1 < part2)
    elif isinstance(part1, str) and isinstance(part2, str):
        return (stage_order[part1] > stage_order[part2]) - (
            stage_order[part1] < stage_order[part2]
        )
    else:
        msg = "Get exception when compare version part1:{part1} and part2:{part2}.".format(
            part1=part1, part2=part2
        )
        LOG.error("STOR_LOG {msg}".format(msg=msg))
        raise exception.VolumeDriverException(message=msg)


def compare_versions(v1, v2):
    v1_parts = parse_version(v1.strip())
    v2_parts = parse_version(v2.strip())

    for a, b in zip(v1_parts, v2_parts):
        result = compare_parts(a, b)
        if result != 0:
            return result
    return 0


class AttrDict(object):
    def __getitem__(self, key):
        return getattr(self, key)

    def __setitem__(self, key, value):
        setattr(self, key, value)

    def __delitem__(self, key):
        delattr(self, key)

    def __contains__(self, key):
        return hasattr(self, key)

    def keys(self):
        return [key for key in self.__dict__.keys() if not key.startswith("_")]

    def values(self):
        return [
            value for key, value in self.__dict__.items() if not key.startswith("_")
        ]

    def items(self):
        return [
            (key, value)
            for key, value in self.__dict__.items()
            if not key.startswith("_")
        ]
