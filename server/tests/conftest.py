"""
Password checks are slow on purpose, and the tests log in hundreds of times. Here they are quick, so
that the Update button, which runs all tests, does not take minutes longer. The installed server never
loads this file. test_password_strength.py guards the real strength.
"""
from app import main

main.PBKDF2_ITERATIONS = 1_000
# This one was already made with the real strength when the module was loaded
main.UNUSED_PASSWORD_HASH = main.hash_password("unused")
