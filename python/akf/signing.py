"""AKF v1.1 — Cryptographic signing and verification using Ed25519."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

from .models import AKF

# The last release whose signatures left out the signer and date. A fixed fact:
# do not change it when bumping the version.
LAST_UNPROTECTED = "1.7.8"

# Left out of the signed bytes up to 1.7.8 (see _canonical_bytes)
_SIGNATURE_FIELDS = {"signature", "signature_algorithm", "public_key_id", "signed_at", "signed_by",
                     "sig", "sig_algo", "key_id", "sig_at", "sig_by"}


def _load_crypto():
    """Lazy-load cryptography library with helpful error."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
        from cryptography.hazmat.primitives import serialization
        return Ed25519PrivateKey, Ed25519PublicKey, serialization
    except ImportError:
        raise ImportError(
            "Cryptographic signing requires the 'cryptography' package. "
            "Install it with: pip install akf[crypto]"
        )


def keygen(key_dir: Optional[str] = None, name: str = "default") -> Tuple[str, str]:
    """Generate an Ed25519 keypair and save to disk.

    Args:
        key_dir: Directory for keys. Defaults to ~/.akf/keys/.
        name: Key name prefix.

    Returns:
        Tuple of (private_key_path, public_key_path).
    """
    Ed25519PrivateKey, _, serialization = _load_crypto()

    if key_dir is None:
        key_dir = str(Path.home() / ".akf" / "keys")
    Path(key_dir).mkdir(parents=True, exist_ok=True)

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    priv_path = os.path.join(key_dir, f"{name}.pem")
    pub_path = os.path.join(key_dir, f"{name}.pub.pem")

    priv_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_bytes = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    with open(priv_path, "wb") as f:
        f.write(priv_bytes)
    os.chmod(priv_path, 0o600)

    with open(pub_path, "wb") as f:
        f.write(pub_bytes)

    return priv_path, pub_path


def key_id_from_public(pub_pem_bytes: bytes) -> str:
    """Compute SHA-256 fingerprint of a public key PEM."""
    return "sha256:" + hashlib.sha256(pub_pem_bytes).hexdigest()[:32]


def _canonical_bytes(unit: AKF, legacy: bool = False) -> bytes:
    """Produce canonical JSON bytes for signing (sorted keys).

    Everything is covered except the signature itself. ``legacy`` is the form used
    up to 1.7.8, which also left out the signer, signing date, key id and algorithm.
    """
    d = unit.to_dict(compact=False)
    for field in _SIGNATURE_FIELDS if legacy else ("signature", "sig"):
        d.pop(field, None)
    return json.dumps(d, sort_keys=True, ensure_ascii=False).encode("utf-8")


def sign(unit: AKF, private_key_path: str, signer: Optional[str] = None) -> AKF:
    """Sign an AKF unit with an Ed25519 private key.

    Args:
        unit: AKF unit to sign.
        private_key_path: Path to PEM-encoded Ed25519 private key.
        signer: Signer identifier (email or agent ID).

    Returns:
        New AKF unit with signature fields populated.
    """
    _, _, serialization = _load_crypto()

    with open(private_key_path, "rb") as f:
        priv_bytes = f.read()

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    private_key = serialization.load_pem_private_key(priv_bytes, password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError("Key is not an Ed25519 private key")

    public_key = private_key.public_key()
    pub_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    # Fill in who signed and when first, so the signature covers them too.
    # Use field names (not aliases) for model_copy
    signed = unit.model_copy(update={
        "signature": None,
        "signature_algorithm": "ed25519",
        "public_key_id": key_id_from_public(pub_pem),
        "signed_at": datetime.now(timezone.utc).isoformat(),
        "signed_by": signer or "unknown",
    })
    sig_bytes = private_key.sign(_canonical_bytes(signed))
    return signed.model_copy(update={"signature": base64.b64encode(sig_bytes).decode("ascii")})


def verify(unit: AKF, public_key_path: str) -> bool:
    """Verify the Ed25519 signature on an AKF unit.

    Signatures made up to 1.7.8 still verify, but do not protect the signer's name
    or the signing date. Use ``signer_is_protected`` before relying on those.

    Args:
        unit: Signed AKF unit.
        public_key_path: Path to PEM-encoded Ed25519 public key.

    Returns:
        True if signature is valid.

    Raises:
        ValueError: If signature is missing or invalid.
    """
    _check(unit, public_key_path)
    return True


def signer_is_protected(unit: AKF, public_key_path: str) -> bool:
    """True if the valid signature also covers ``signed_by`` and ``signed_at``.

    False for a valid signature made up to 1.7.8: anyone could have changed those
    two fields. Raises ValueError, like ``verify``, if the signature is not valid.
    """
    return _check(unit, public_key_path)


def _check(unit: AKF, public_key_path: str) -> bool:
    _, _, serialization = _load_crypto()

    if not unit.signature:
        raise ValueError("Unit has no signature")

    with open(public_key_path, "rb") as f:
        pub_bytes = f.read()

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    public_key = serialization.load_pem_public_key(pub_bytes)
    if not isinstance(public_key, Ed25519PublicKey):
        raise ValueError("Key is not an Ed25519 public key")

    sig_bytes = base64.b64decode(unit.signature)

    from cryptography.exceptions import InvalidSignature
    for legacy in (False, True):
        try:
            public_key.verify(sig_bytes, _canonical_bytes(unit, legacy))
            return not legacy
        except InvalidSignature:
            continue
    raise ValueError("Signature verification failed — data may have been tampered with")
