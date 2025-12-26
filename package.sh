#!/bin/sh

version=$1
if [ -z "$version" ]; then
    echo "Usage: package.sh VERSION"
    exit 1
fi

sed -i "s/@VERSION_TO_BE_REPLACED@/${version}/" setup.py
sed -i "s/@VERSION_TO_BE_REPLACED@/${version}/" stor_driver/driver/driver_stor.py

python setup.py sdist --formats=zip
