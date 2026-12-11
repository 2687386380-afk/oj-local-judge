// 工具自测用：故意写错（输出 a - b），用来验证 WA 判定。
#include <iostream>
using namespace std;

int main() {
    long long a, b;
    if (!(cin >> a >> b)) return 0;
    cout << a - b << "\n";
    return 0;
}
