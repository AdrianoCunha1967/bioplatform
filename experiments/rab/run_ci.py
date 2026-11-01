"""Run the regional-access experiment's synthetic tests; never enable runtime access."""
import pathlib
import socket
import sys
import unittest

if sys.version_info[:2] != (3, 12):
    raise SystemExit('Python 3.12 is required')


def deny_network(*args, **kwargs):
    raise RuntimeError('Common socket calls disabled in this test process')


for name in ('connect', 'connect_ex', 'bind', 'sendto'):
    setattr(socket.socket, name, deny_network)
socket.create_connection = deny_network
socket.getaddrinfo = deny_network

root = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
test_dir = root / 'experiments' / 'rab'
required = {'test_rab_transport', 'test_session_adapter'}
loader = unittest.TestLoader()
suite = loader.discover(str(test_dir), pattern='test_*.py')


def cases(node):
    for item in node:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


discovered = {item.__class__.__module__ for item in cases(suite)}
if not required <= discovered or suite.countTestCases() < 72:
    raise SystemExit('RAB test discovery is incomplete')
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.testsRun < 72 or result.skipped or result.expectedFailures or not result.wasSuccessful():
    raise SystemExit(1)
