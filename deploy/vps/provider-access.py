#!/usr/bin/env python3
"""Provider operations using private credentials, with no secret logging."""

import argparse
import json
from pathlib import Path
import urllib.parse
import urllib.request

CONFIG = Path(__file__).resolve().parents[2] / "secrets/failover-access.json"
DNS = "https://api.selectel.ru/domains/v2"


class Providers:
    def __init__(self):
        self.config = json.loads(CONFIG.read_text())
        self.token = None

    def billing(self, function, **params):
        config = self.config
        data = urllib.parse.urlencode(
            {
                "authinfo": config["firstvds_login"] + ":" + config["firstvds_password"],
                "func": function,
                "out": "json",
                **params,
            }
        ).encode()
        with urllib.request.urlopen(
            "https://my.firstvds.ru/billmgr", data=data, timeout=30
        ) as response:
            doc = json.load(response)["doc"]
        if "error" in doc:
            raise RuntimeError("FirstVDS rejected operation " + function)
        return doc

    def server(self, server_id):
        for item in self.billing("vds").get("elem", []):
            if item.get("id", {}).get("$") == server_id:
                return {
                    key: value.get("$") for key, value in item.items() if isinstance(value, dict)
                }
        raise RuntimeError("Server not found")

    def dns(self, path, method="GET", data=None):
        if not self.token:
            config = self.config
            auth = {
                "identity": {
                    "methods": ["password"],
                    "password": {
                        "user": {
                            "name": config["selectel_username"],
                            "domain": {"name": config["selectel_account"]},
                            "password": config["selectel_password"],
                        }
                    },
                },
                "scope": {"project": {"id": config["selectel_project"]}},
            }
            request = urllib.request.Request(
                "https://cloud.api.selcloud.ru/identity/v3/auth/tokens",
                data=json.dumps({"auth": auth}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                self.token = response.headers["X-Subject-Token"]
        request = urllib.request.Request(
            DNS + path,
            method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"X-Auth-Token": self.token, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            return json.loads(body) if body else None

    def app_record(self):
        zones = self.dns("/zones")["result"]
        zone = next(item for item in zones if item["name"] == "laborexchange.ru.")
        path = f"/zones/{zone['id']}/rrset"
        records = self.dns(path)["result"]
        record = next(
            item
            for item in records
            if item["name"] == "app.laborexchange.ru." and item["type"] == "A"
        )
        return path + "/" + record["id"], record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["status", "ttl", "dns-primary", "dns-standby", "stop-primary", "start-primary"],
    )
    args = parser.parse_args()
    providers = Providers()
    if args.action == "status":
        _, record = providers.app_record()
        server = providers.server(providers.config["primary_server_id"])
        print(
            json.dumps(
                {
                    "ttl": record["ttl"],
                    "records": record["records"],
                    "primary": {
                        key: server.get(key)
                        for key in ("item_status", "show_start", "show_stop", "show_hardstop")
                    },
                },
                ensure_ascii=False,
            )
        )
    elif args.action in {"ttl", "dns-primary", "dns-standby"}:
        path, record = providers.app_record()
        records = record["records"]
        if args.action != "ttl":
            address = "168.113.184.139" if args.action == "dns-primary" else "168.113.186.159"
            records = [{"content": address, "disabled": False}]
        providers.dns(path, "PATCH", {"ttl": 60, "records": records})
        print("DNS update completed")
    else:
        function = "vds.stop.confirm" if args.action == "stop-primary" else "vds.start"
        params = {"elid": providers.config["primary_server_id"]}
        if args.action == "stop-primary":
            params.update(sok="ok", force="on")
        providers.billing(function, **params)
        print("Provider accepted power operation")


if __name__ == "__main__":
    main()
