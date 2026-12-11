// 工具自测用：故意把结果截断成 32 位（模拟「没开 long long」），用来验证 WA 判定。
#include <iostream>
using namespace std;

int main() {
    long long n;
    if (!(cin >> n)) return 0;
    long long s = n * (n + 1) / 2;
    unsigned int wrong = (unsigned int)s;
    cout << wrong << "\n";
    return 0;
}
