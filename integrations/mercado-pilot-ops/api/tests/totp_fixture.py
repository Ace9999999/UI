from base64 import b32decode

from backend import pilot_totp


def operator_code(account, offset=0):
    seed = b32decode(account["totp"]["secret"])
    return pilot_totp._code(seed, pilot_totp.now()//pilot_totp.PERIOD + offset)
