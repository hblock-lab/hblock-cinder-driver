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

import hashlib
import hmac
import sys
from oslo_log import log as logging

LOG = logging.getLogger(__name__)


class Auth(object):
    """
    Auth class for http signature.
    """

    @classmethod
    def make_auth(
        cls, date, stor_api_user, stor_api_password, signature_name, sign_version
    ):
        """
        Make a signature for http request of StorAPI.
        :param date: Gmt time of now
        :param stor_api_user: StorAPI user
        :param stor_api_password: StorAPI password
        :param signature_name: StorAPI signature name
        :param sign_version: StorAPI signature version
        :return:
        """
        LOG.debug(
            "STOR_LOG make_auth sign_version is {sign_version}".format(
                sign_version=sign_version
            )
        )
        if sign_version == "v1":
            return cls.generate_signature_v1(
                signature_name, stor_api_user, stor_api_password, date
            )
        else:
            return cls.generate_signature_v2(
                signature_name, stor_api_user, stor_api_password, date
            )

    @classmethod
    def generate_signature_v1(
        cls, signature_name, stor_api_user, stor_api_password, date
    ):
        if sys.version_info[0] == 2:
            hash_pw = hashlib.sha256(stor_api_password).hexdigest()
            auth = hashlib.sha256(date + "\n" + hash_pw).hexdigest()
            return signature_name + " " + stor_api_user + ":" + auth
        else:
            hash_pw = hashlib.sha256(stor_api_password.encode("utf-8")).hexdigest()
            auth = hashlib.sha256((date + "\n" + hash_pw).encode("utf-8")).hexdigest()
            return signature_name + " " + stor_api_user + ":" + auth

    @classmethod
    def generate_signature_v2(
        cls, signature_name, stor_api_user, stor_api_password, date
    ):
        if sys.version_info[0] == 2:
            hash_pw = hashlib.sha256(stor_api_password).hexdigest()
            auth = cls.generate_hmac(hash_pw, date + "\n" + hash_pw)
            return signature_name + " " + stor_api_user + ":" + auth
        else:
            hash_pw = hashlib.sha256(stor_api_password.encode("utf-8")).hexdigest()
            auth = cls.generate_hmac(
                hash_pw.encode("utf-8"), (date + "\n" + hash_pw).encode("utf-8")
            )
            return signature_name + " " + stor_api_user + ":" + auth

    @classmethod
    def generate_hmac(cls, key, data):
        signature = hmac.new(key, data, hashlib.sha256).hexdigest()
        return signature
