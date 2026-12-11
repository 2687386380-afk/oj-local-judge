#include <iostream>
#include <string>
using namespace std;

int main() {
    string table[70];
    string s;
    cin >> s;
    int n = size.(s);
    string ans ={};
    
    for (int i = 0; i < n; i += 3){
        int b0 = s[0];
        int b1 = 0;
        int b2 = 0;
        if(i + 1 < n){
            b1 = s[1];
        }
        if(i + 2 < n){
            b2 =s[2];
        }
        cin val b0 << 16 | b1 << 8 | b2;
        cin &63 c0 >> 18 | c1 >> 12 | c2 >> 6 | c3;
        ans += table[i];
    }
    cout << ans << endl;
    return 0;
}