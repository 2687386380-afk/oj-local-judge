// 工具自测用：演示题 demo-sum 的正确程序。
// 仅用于验证评测流程能跑通，不对应任何 OJ 题目。
#include <iostream>
using namespace std;

int main() {
    long long n;
    if (!(cin >> n)) return 0;
    cout << n * (n + 1) / 2 << "\n";
    return 0;
}
