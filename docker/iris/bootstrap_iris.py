"""Idempotent IRIS FHIR bootstrap script.
# pyright: reportAttributeAccessIssue=none
# type: ignore

Configures IRIS for Health via embedded irispython:
1. Unexpires passwords locally for demo use.
2. Installs the FHIRSERVER foundation namespace if absent (HS.Util.Installer.Foundation).
3. Installs the /fhir/r4 endpoint with JsonAdvSQL strategy and hl7.fhir.r4.core@4.0.1 metadata
   (HS.FHIRServer.Installer InstallNamespace / InstallInstance).
"""

from __future__ import annotations

import sys


def zn(namespace: str) -> None:
    import iris

    iris.execute(f'zn "{namespace}"')


def unexpire_passwords() -> None:
    import iris

    print("[bootstrap] Unexpiring passwords in %SYS...")
    zn("%SYS")
    iris.Security.Users.UnExpireUserPasswords("*")
    print("[bootstrap] Passwords unexpired.")


def ensure_foundation_namespace(namespace: str = "FHIRSERVER") -> None:
    import iris

    zn("HSLIB")
    if not iris._SYS.Namespace.Exists(namespace):
        print(f"[bootstrap] Creating foundation namespace '{namespace}'...")
        status = iris.HS.Util.Installer.Foundation.Install(namespace)
        print(f"[bootstrap] Foundation namespace '{namespace}' created (status: {status}).")
    else:
        print(f"[bootstrap] Foundation namespace '{namespace}' already exists.")


def ensure_fhir_endpoint(
    namespace: str = "FHIRSERVER",
    endpoint: str = "/fhir/r4",
    strategy_class: str = "HS.FHIRServer.Storage.JsonAdvSQL.InteractionsStrategy",
    metadata: str = "hl7.fhir.r4.core@4.0.1",
) -> None:
    import iris

    zn(namespace)
    exists = iris.HS.FHIRServer.ServiceInstance.ExistsByUrl(endpoint)
    if exists:
        print(f"[bootstrap] FHIR endpoint '{endpoint}' already exists, skipping installation.")
        return

    print(f"[bootstrap] Installing FHIR endpoint '{endpoint}' with strategy {strategy_class}...")
    iris.HS.FHIRServer.Installer.InstallNamespace()
    iris.HS.FHIRServer.Installer.InstallInstance(endpoint, strategy_class, metadata)
    print(f"[bootstrap] FHIR endpoint '{endpoint}' successfully installed.")


def main() -> int:
    try:
        import iris  # noqa: F401  # availability probe for the embedded IRIS runtime
    except ImportError as exc:
        print(f"[bootstrap] ERROR: Embedded iris module not available: {exc}", file=sys.stderr)
        return 1

    try:
        unexpire_passwords()
        ensure_foundation_namespace("FHIRSERVER")
        ensure_fhir_endpoint(
            namespace="FHIRSERVER",
            endpoint="/fhir/r4",
            strategy_class="HS.FHIRServer.Storage.JsonAdvSQL.InteractionsStrategy",
            metadata="hl7.fhir.r4.core@4.0.1",
        )
        zn("USER")
        print("[bootstrap] IRIS bootstrap finished successfully.")
        return 0
    except Exception as exc:  # noqa: BLE001  # IRIS raises JVM exceptions without a Python base class
        print(f"[bootstrap] ERROR during IRIS bootstrap: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
