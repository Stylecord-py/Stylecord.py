import os
import time

def get_pid():
    return os.getpid()

def cpu_bound(n = 30000):
    return sum(i * i for i in range(n))

def io_bound(seconds = 0.01):
    time.sleep(seconds)
    return seconds

def busy_pid(n = 300000):
    cpu_bound(n)
    return os.getpid()

def boom():
    raise ValueError("boom")
