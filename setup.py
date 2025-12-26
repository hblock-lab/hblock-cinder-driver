#!/usr/bin/env python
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

from setuptools import setup, find_packages
import os
import subprocess

# Set a reasonable umask.
os.umask(0o022)
# Make all local files readable and all directories listable.
subprocess.call(["chmod", "-R", "a+rX", "."])
setup(
    name="hblock-cinder-driver",
    version="@VERSION_TO_BE_REPLACED@",
    author="CTYUN",
    author_email="hblock@chinatelecom.cn",
    description=(
        "The Cinder plugin of HBlock allows the Cinder component of OpenStack to use virtual LUN provided by HBlock as backend storage for Cinder volumes."
    ),
    license="Apache License, Version 2.0",
    keywords="distributed block storage, green, lightweight, hybrid deployment",
    url="https://www.ctyun.cn/document/10066310/10725143",
    packages=find_packages(),
    classifiers=[
        "Development Status :: 5 - Production/Stable",
        "Programming Language :: Python :: 2",
        "Programming Language :: Python :: 3",
        "License :: Apache License 2.0",
    ],
    zip_safe=False,
)
