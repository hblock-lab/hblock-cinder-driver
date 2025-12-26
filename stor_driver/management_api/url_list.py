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
import copy


class UrlList(object):
    """Thread safe list class."""

    _url_instance_lock = threading.Lock()
    _url_list_lock = threading.Lock()

    def __init__(self):
        """initialization"""
        self._list = []

    def append_safe(self, e):
        """
        Append element at the end of the list.
        :param e: element
        :return: nothing
        """
        with self._url_instance_lock:
            pos = self._list.index(e) if e in self._list else None
            if pos is None:
                self._list.append(e)

    def remove_safe(self, e):
        """
        Remove a element from the list.
        :param e: element
        :return: nothing
        """
        with self._url_list_lock:
            pos = self._list.index(e) if e in self._list else None
            if pos is not None:
                self._list.remove(e)

    def get_copy(self):
        """
        Get a copy of the copy.
        :return: list copy
        """
        with self._url_list_lock:
            if len(self._list) > 0:
                return copy.copy(self._list)
            else:
                return None

    def size(self):
        """
        Get size of the list.
        :return: list size
        """
        with self._url_list_lock:
            return len(self._list)

    def get(self, pos):
        """
        Gets the element at the specified location.
        :param pos: location
        :return: element
        """
        with self._url_list_lock:
            if 0 <= pos < len(self._list):
                return self._list[pos]
            else:
                return None
