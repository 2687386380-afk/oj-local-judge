// 工具自测用：死循环，用来验证 TLE 判定。
#include <iostream>
using namespace std;

int main() {
    long long a, b;
    cin >> a >> b;  // 不检查读取结果，保证任何输入都会进入死循环
    volatile long long spin = 0;
    while (true) {
        spin = spin + 1;
    }
    return 0;
}
