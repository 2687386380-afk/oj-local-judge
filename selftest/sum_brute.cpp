// 工具自测用：对拍里的暴力程序（逐个累加），对应演示题 demo-sum。
#include <iostream>
using namespace std;

int main() {
    long long n;
    if (!(cin >> n)) return 0;
    long long s = 0;
    for (long long i = 1; i <= n; i++) s += i;
    cout << s << "\n";
    return 0;
}
