import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from packaging.requirements import Requirement
from openlinktoken_cli.extension import extension_bundle
from openlinktoken_ext_truveta.util.extension_bundles import (
    SUPPORTED_BUNDLE_TARGETS,
    create_extension_bundle_assets,
)

_SUPPORTED_BUNDLE_PAIRS = [
    (target, python_abi)
    for target, python_abis in SUPPORTED_BUNDLE_TARGETS.items()
    for python_abi in python_abis
]


def _write_wheel(
    path, distribution_name, version, *, requirements=(), entry_point=None
):
    normalized_name = distribution_name.replace("-", "_")
    dist_info = f"{normalized_name}-{version}.dist-info"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            f"{dist_info}/METADATA",
            f"Metadata-Version: 2.1\nName: {distribution_name}\nVersion: {version}\n"
            + "".join(
                f"Requires-Dist: {requirement}\n" for requirement in requirements
            ),
        )
        if entry_point:
            archive.writestr(
                f"{dist_info}/entry_points.txt",
                f"[openlinktoken.extensions]\n{entry_point}\n",
            )
    return path


@pytest.mark.parametrize(("target", "python_abi"), _SUPPORTED_BUNDLE_PAIRS)
def test_create_extension_bundle_assets_writes_flat_hash_locked_bundle(
    tmp_path, target, python_abi
):
    extension_wheel = _write_wheel(
        tmp_path / "openlinktoken_ext_truveta-1.2.3-py3-none-any.whl",
        "openlinktoken-ext-truveta",
        "1.2.3",
    )
    dependency_wheel_dir = tmp_path / "dependencies"
    dependency_wheel_dir.mkdir()
    dependency_wheel = _write_wheel(
        dependency_wheel_dir / "requests-2.0.0-py3-none-any.whl",
        "requests",
        "2.0.0",
    )

    bundle_path, checksum_path = create_extension_bundle_assets(
        "1.2.3",
        target,
        python_abi,
        extension_wheel,
        dependency_wheel_dir,
        tmp_path / "assets",
    )

    assert bundle_path.name == (
        f"openlinktoken-ext-truveta-1.2.3-{target}-{python_abi}.zip"
    )
    assert checksum_path.read_text(encoding="utf-8") == (
        f"{hashlib.sha256(bundle_path.read_bytes()).hexdigest()}  {bundle_path.name}\n"
    )
    with zipfile.ZipFile(bundle_path) as archive:
        assert set(archive.namelist()) == {
            "bundle-manifest.json",
            extension_wheel.name,
            dependency_wheel.name,
        }
        manifest = json.loads(archive.read("bundle-manifest.json"))
        records = {record["name"]: record for record in manifest["wheels"]}
        assert manifest["schema_version"] == 1
        assert manifest["extension"] == {"name": "truveta", "version": "1.2.3"}
        assert manifest["target"] == target
        assert manifest["python_abi"] == python_abi
        assert records["openlinktoken-ext-truveta"]["filename"] == extension_wheel.name
        assert records["openlinktoken-ext-truveta"]["tags"] == ["py3-none-any"]
        assert records["openlinktoken-ext-truveta"]["version"] == "1.2.3"
        assert (
            records["openlinktoken-ext-truveta"]["sha256"]
            == hashlib.sha256(extension_wheel.read_bytes()).hexdigest()
        )
        assert records["requests"]["version"] == "2.0.0"
        assert records["requests"]["tags"] == ["py3-none-any"]
        assert (
            records["requests"]["sha256"]
            == hashlib.sha256(dependency_wheel.read_bytes()).hexdigest()
        )


def test_create_extension_bundle_assets_rejects_core_distributions(tmp_path):
    extension_wheel = _write_wheel(
        tmp_path / "openlinktoken_ext_truveta-1.2.3-py3-none-any.whl",
        "openlinktoken-ext-truveta",
        "1.2.3",
    )
    dependency_wheel_dir = tmp_path / "dependencies"
    dependency_wheel_dir.mkdir()
    _write_wheel(
        dependency_wheel_dir / "openlinktoken-2.2.1-py3-none-any.whl",
        "openlinktoken",
        "2.2.1",
    )
    output_dir = tmp_path / "assets"

    with pytest.raises(ValueError, match="must not include OpenLinkToken core"):
        create_extension_bundle_assets(
            "1.2.3",
            "linux-x64",
            "cp312",
            extension_wheel,
            dependency_wheel_dir,
            output_dir,
        )

    assert not output_dir.exists()


@pytest.mark.parametrize(
    ("core_httpx", "compatible"),
    [("0.28.1", False), ("0.29.0", True), ("0.30.0", False)],
)
def test_bundle_reuses_compatible_core_httpx(
    tmp_path, monkeypatch, core_httpx, compatible
):
    """Use the core's HTTP client only when the extension metadata allows it."""
    tomllib = pytest.importorskip("tomllib")

    project = tomllib.loads(
        (Path(__file__).parents[4] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    httpx_requirement = next(
        requirement
        for requirement in project["dependencies"]
        if Requirement(requirement).name == "httpx"
    )
    extension_wheel = _write_wheel(
        tmp_path / "openlinktoken_ext_truveta-1.2.3-py3-none-any.whl",
        "openlinktoken-ext-truveta",
        "1.2.3",
        requirements=(httpx_requirement,),
        entry_point="truveta = openlinktoken_ext_truveta.extension:TruvetaExtension",
    )
    dependencies = tmp_path / "dependencies"
    dependencies.mkdir()
    _write_wheel(dependencies / "httpx-0.29.0-py3-none-any.whl", "httpx", "0.29.0")
    bundle, _ = create_extension_bundle_assets(
        "1.2.3",
        "linux-x64",
        "cp312",
        extension_wheel,
        dependencies,
        tmp_path / "assets",
    )
    monkeypatch.setattr(
        extension_bundle, "current_extension_target", lambda: ("linux-x64", "cp312")
    )

    if compatible:
        wheels = extension_bundle.extract_and_validate_bundle(
            bundle,
            tmp_path / "extracted",
            expected_name="truveta",
            expected_version="1.2.3",
            core_inventory={"httpx": core_httpx},
        )
        assert [wheel.name for wheel in wheels] == ["openlinktoken-ext-truveta"]
    else:
        with pytest.raises(
            extension_bundle.BundleValidationError,
            match="core dependency conflict for 'httpx'",
        ):
            extension_bundle.extract_and_validate_bundle(
                bundle,
                tmp_path / "extracted",
                expected_name="truveta",
                expected_version="1.2.3",
                core_inventory={"httpx": core_httpx},
            )


def test_create_extension_bundle_assets_rejects_extension_version_mismatch(
    tmp_path,
):
    extension_wheel = _write_wheel(
        tmp_path / "openlinktoken_ext_truveta-9.9.9-py3-none-any.whl",
        "openlinktoken-ext-truveta",
        "9.9.9",
    )
    dependency_wheel_dir = tmp_path / "dependencies"
    dependency_wheel_dir.mkdir()

    with pytest.raises(ValueError, match="does not match release version"):
        create_extension_bundle_assets(
            "1.2.3",
            "linux-x64",
            "cp312",
            extension_wheel,
            dependency_wheel_dir,
            tmp_path / "assets",
        )
