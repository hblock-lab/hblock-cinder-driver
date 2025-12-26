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


class VolumeLockDict(object):
    """"""

    _dict_lock = threading.Lock()
    _instance_lock = threading.Lock()

    @classmethod
    def instance(cls):
        """
        Singleton interface
        :param args:
        :param kwargs:
        :return:
        """
        with VolumeLockDict._instance_lock:
            if not hasattr(VolumeLockDict, "_instance"):
                VolumeLockDict._instance = VolumeLockDict()
        return VolumeLockDict._instance

    def __init__(self):
        """"""
        self._dict = {}

    def set_if_not_exit_and_get(self, key):
        with self._dict_lock:
            value = self._dict.get(key, None)
            if value is None:
                value = threading.Lock()
                self._dict.update({key: value})
            # key count ++
            key_count = key + "_count"
            num = self._dict.get(key_count, 0)
            num += 1
            self._dict.update({key_count: num})
            return value

    def remove(self, key):
        with self._dict_lock:
            # key_count --
            # key_count is 0 del
            key_count = key + "_count"
            num = self._dict.get(key_count, 0)
            if num == 0:
                return
            num -= 1
            if num == 0:
                del self._dict[key]
                del self._dict[key_count]
            else:
                self._dict.update({key_count: num})
