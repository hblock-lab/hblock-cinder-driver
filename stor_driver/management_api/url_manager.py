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

import threading
from .url_list import UrlList

from oslo_log import log as logging

LOG = logging.getLogger(__name__)

"""
 1 Add config api endpoints int to success list.
 2 Get a endpoint from success list head for request, if success list empty, get it random location of failed list.
   If request failed, move to failed list if it was not in failed list.
 3 scan failed list,()
   if last try time excceed 10 second , retry. retry sucess move to success list.
 """


class UrlStor(object):
    """url object class"""

    def __init__(self, url_str, fuc_success, fuc_fail):
        """
        initialization
        :param url_str: string of url
        :param fuc_success: the fuction called after execute successed
        :param fuc_fail: the fuction called after execute failed
        """
        self._url = url_str
        self._status = True
        self._fuc_suc = fuc_success
        self._fuc_fail = fuc_fail

    def success(self):
        """
        successed
        :return:
        """
        self._fuc_suc(self)

    def fail(self):
        """
        failed
        :return:
        """
        self._fuc_fail(self)

    def get_address(self):
        """
        Get string of the url.
        :return: string of url
        """
        return self._url


class UrlManager(threading.Thread):
    """
    Url Manager class.
    """

    _instance_lock = threading.Lock()
    _ab_list_lock = threading.Lock()

    INSTANCE_MAP = {}

    @classmethod
    def set_instance(cls, conf):
        group = conf.volume_backend_name
        if not group in UrlManager.INSTANCE_MAP:
            with UrlManager._instance_lock:
                if not group in UrlManager.INSTANCE_MAP:
                    UrlManager.INSTANCE_MAP[group] = UrlManager(
                        conf.stor_api_endpoint, conf.url_scan_interval
                    )
        return UrlManager.INSTANCE_MAP[group]

    @classmethod
    def get_instance(cls, conf):
        group = conf.volume_backend_name
        return UrlManager.INSTANCE_MAP[group]

    def __init__(self, list_url, scan_interval):
        """
        initialization
        :param list_url: list of url
        """
        super(UrlManager, self).__init__()
        self._list_success = UrlList()
        self._list_fail = UrlList()
        self._size = len(list_url)
        self._scan_interval = scan_interval
        for url in list_url:
            self._list_success.append_safe(
                UrlStor(url, self.url_successed, self.url_failed)
            )
        self.setDaemon(True)

    def url_failed(self, url):
        """
        Received event of url failed.
        :param url: url
        :return: nothing
        """
        with self._ab_list_lock:
            self._list_success.remove_safe(url)
            self._list_fail.append_safe(url)

    def url_successed(self, url):
        """
        Received event of url successed.
        :param url: url
        :return: nothing
        """
        with self._ab_list_lock:
            self._list_success.append_safe(url)
            self._list_fail.remove_safe(url)

    def get_size(self):
        return self._size

    def get_url(self):
        """
        Get an available url object.
        :return: url. type: Url object.
        """
        if self._list_success.size() > 0:
            return self._list_success.get(0)
        elif self._list_fail.size() > 0:
            with self._ab_list_lock:
                first_url = self._list_fail.get(0)
                self._list_fail.remove_safe(first_url)
                self._list_fail.append_safe(first_url)
                return first_url
        else:
            return None
