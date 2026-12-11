# -*- coding: utf-8 -*-
"""工具自测用的数据生成器：打印一行 n（1..1000）。

duipai.py 会把随机种子作为 argv[1] 传进来，生成器可以用它保证可复现。
"""
import random
import sys

seed = int(sys.argv[1]) if len(sys.argv) > 1 else 0
random.seed(seed)
print(random.randint(1, 1000))
