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
from . import volume_lock_dict


class VolumeLock(object):
    """
    Driver util class.
    """

    def __init__(self, name):
        self._name = name

    def __enter__(self):
        """"""
        self._lock = volume_lock_dict.VolumeLockDict.instance().set_if_not_exit_and_get(
            self._name
        )
        self._lock.acquire()

    def __exit__(self, exc_type, exc_val, exc_tb):
        """"""
        self._lock.release()
        volume_lock_dict.VolumeLockDict.instance().remove(self._name)
