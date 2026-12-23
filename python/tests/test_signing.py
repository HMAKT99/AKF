"""Tests for AKF Ed25519 signing and verification."""

import pytest

cryptography = pytest.importorskip("cryptography")

from click.testing import CliRunner

from akf.cli import main
from akf.core import create, load
from akf.signing import keygen, sign, signer_is_protected, verify


@pytest.fixture
def key_pair(tmp_path):
    """Generate a fresh keypair in tmp_path."""
    priv, pub = keygen(key_dir=str(tmp_path), name="test")
    return priv, pub


@pytest.fixture
def sample_unit():
    return create("Revenue $4.2B", confidence=0.98, source="SEC 10-Q")


class TestKeygen:
    def test_creates_files(self, tmp_path):
        priv, pub = keygen(key_dir=str(tmp_path))
        assert (tmp_path / "default.pem").exists()
        assert (tmp_path / "default.pub.pem").exists()

    def test_pem_format(self, tmp_path):
        priv, pub = keygen(key_dir=str(tmp_path))
        priv_content = open(priv, "rb").read()
        pub_content = open(pub, "rb").read()
        assert b"BEGIN PRIVATE KEY" in priv_content
        assert b"END PRIVATE KEY" in priv_content
        assert b"BEGIN PUBLIC KEY" in pub_content
        assert b"END PUBLIC KEY" in pub_content

    def test_custom_name(self, tmp_path):
        priv, pub = keygen(key_dir=str(tmp_path), name="mykey")
        assert priv.endswith("mykey.pem")
        assert pub.endswith("mykey.pub.pem")
        assert (tmp_path / "mykey.pem").exists()
        assert (tmp_path / "mykey.pub.pem").exists()


class TestSignVerify:
    def test_sign_adds_fields(self, key_pair, sample_unit):
        priv, pub = key_pair
        signed = sign(sample_unit, priv, signer="test@example.com")
        assert signed.signature is not None
        assert signed.signature_algorithm == "ed25519"
        assert signed.public_key_id is not None
        assert signed.signed_at is not None
        assert signed.signed_by == "test@example.com"

    def test_roundtrip(self, key_pair, sample_unit):
        priv, pub = key_pair
        signed = sign(sample_unit, priv)
        assert verify(signed, pub) is True

    def test_tampered_rejects(self, key_pair, sample_unit):
        priv, pub = key_pair
        signed = sign(sample_unit, priv)
        # Tamper with the signed unit
        tampered = signed.model_copy(update={
            "claims": [signed.claims[0].model_copy(update={"content": "TAMPERED"})]
        })
        with pytest.raises(ValueError, match="tampered"):
            verify(tampered, pub)

    def test_unsigned_raises(self, key_pair, sample_unit):
        _, pub = key_pair
        with pytest.raises(ValueError, match="no signature"):
            verify(sample_unit, pub)

    def test_different_keys_fail(self, tmp_path, sample_unit):
        priv_a, _ = keygen(key_dir=str(tmp_path / "a"), name="a")
        _, pub_b = keygen(key_dir=str(tmp_path / "b"), name="b")
        signed = sign(sample_unit, priv_a)
        with pytest.raises(ValueError):
            verify(signed, pub_b)


class TestSignerIsCovered:
    @pytest.mark.parametrize("change", [
        {"signed_by": "boss"}, {"signed_at": "2030-01-01T00:00:00+00:00"}, {"signed_by": None},
        {"public_key_id": "sha256:0"},
    ])
    def test_changing_signer_details_rejects(self, key_pair, sample_unit, change):
        priv, pub = key_pair
        signed = sign(sample_unit, priv, signer="ci")
        assert signer_is_protected(signed, pub) is True
        with pytest.raises(ValueError, match="tampered"):
            verify(signed.model_copy(update=change), pub)

    def test_survives_save_and_load_and_signing_again(self, key_pair, sample_unit, tmp_path):
        priv, pub = key_pair
        path = tmp_path / "u.akf"
        sign(sign(sample_unit, priv, signer="a"), priv, signer="b").save(str(path))
        loaded = load(str(path))
        assert loaded.signed_by == "b" and signer_is_protected(loaded, pub) is True


# Signed by the released 1.7.8, which left the signer and date out of the signature.
LEGACY_PUB = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAB55Gf945a7miGaP6fBvcyosGk2VLPb/nUBKa+iqiLUQ=
-----END PUBLIC KEY-----
"""
LEGACY_UNIT = '{"v": "1.0", "claims": [{"c": "Revenue $4.2B", "t": 0.98, "id": "a5131786", "src": "SEC 10-Q", "tier": 3, "ver": false, "ai": false}], "id": "akf-9a7c7ba4aaf9", "at": "2026-12-23T05:10:09.079426+00:00", "label": "internal", "inherit": true, "ext": false, "sv": "1.1", "sig": "+jj7oeEetNJx1zUUMEvZ6uD/OhQXbX7NQJVifiQBL+PVAYV/fY5r9I6UUiLb6BY6+5hOJTG1rXB0ST38jGwWBQ==", "sig_algo": "ed25519", "key_id": "sha256:a2955bfbb0b72758826aa2f6e1ee7d49", "sig_at": "2026-12-23T05:10:09.080006+00:00", "sig_by": "ci"}'


class TestOlderSignatures:
    @pytest.fixture
    def legacy(self, tmp_path):
        (tmp_path / "l.pub.pem").write_text(LEGACY_PUB)
        (tmp_path / "old.akf").write_text(LEGACY_UNIT)
        return str(tmp_path / "old.akf"), str(tmp_path / "l.pub.pem")

    def test_still_verify_but_signer_is_not_protected(self, legacy):
        unit, pub = load(legacy[0]), legacy[1]
        assert verify(unit, pub) is True
        assert signer_is_protected(unit, pub) is False
        with pytest.raises(ValueError, match="tampered"):
            verify(unit.model_copy(update={"claims": []}), pub)

    def test_cli_warns(self, legacy):
        out = CliRunner().invoke(main, ["verify", legacy[0], "--key", legacy[1]])
        assert out.exit_code == 0
        assert "Signature valid" in out.output and "NOT covered" in out.output
        assert "1.7.8 or earlier" in out.output
