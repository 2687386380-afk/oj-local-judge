// 工具自测用：对拍里的「我的程序」，带一个隐蔽错误（n 是 7 的倍数时多 1）。
#include <iostream>
using namespace std;

int main() {
    long long n;
    if (!(cin >> n)) return 0;
    long long s = n * (n + 1) / 2;
    if (n % 7 == 0) s += 1;
    cout << s << "\n";
    return 0;
}
