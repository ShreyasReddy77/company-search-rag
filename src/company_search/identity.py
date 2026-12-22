"""Turns a Neon Auth token into a user id, or refuses it. Hides fetching the public keys and checking the signature."""

from urllib.parse import urlsplit

import jwt

# PyJWT's default is 30 s, and a request waits while the keys are fetched.
KEY_FETCH_TIMEOUT_SECONDS = 5


class TokenRefusedError(Exception):
    """The token does not prove who is calling."""


class SignInUnavailableError(Exception):
    """The keys could not be fetched or read, so no token can be checked."""


class TokenVerifier:
    def __init__(self, auth_base_url: str) -> None:
        address = urlsplit(auth_base_url)
        # Neon Auth uses its address without the path as both issuer and audience.
        self._origin = f"{address.scheme}://{address.netloc}"
        self._keys = jwt.PyJWKClient(f"{auth_base_url}/.well-known/jwks.json", timeout=KEY_FETCH_TIMEOUT_SECONDS)

    def user_id(self, token: str) -> str:
        try:
            # On its own, so that keys we can't get or read are never mistaken for a bad token.
            self._keys.get_signing_keys()
        except (jwt.PyJWTError, ValueError, OSError) as error:
            raise SignInUnavailableError from error
        try:
            claims = jwt.decode(
                token,
                self._keys.get_signing_key_from_jwt(token),
                algorithms=["EdDSA"],
                issuer=self._origin,
                audience=self._origin,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as error:
            raise SignInUnavailableError from error
        except (jwt.InvalidTokenError, jwt.PyJWKClientError) as error:
            raise TokenRefusedError from error
        user_id: str = claims["sub"]
        return user_id
