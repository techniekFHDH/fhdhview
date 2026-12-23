# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Print the value for ``api_password_hash`` in fhdhview/core/config.py."""

from getpass import getpass

from fhdhview.core.passwords import hash_password

if __name__ == "__main__":
    print(hash_password(getpass("New admin password: ")))
