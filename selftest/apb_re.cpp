// 工具自测用：以非零退出码结束，用来验证 RE 判定。
#include <iostream>
using namespace std;

int main() {
    long long a, b;
    cin >> a >> b;
    cerr << "demo: runtime error\n";
    return 3;
}
