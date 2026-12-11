#include <iostream>
#include <string>
using namespace std;

int main() {
    string table = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    string s;
    cin >> s;
    int n = s.size.();
    string ans ={};
    
    for (int i = 0; i < n; i += 3){
        int b0 = s[i];
        int b1 = 0;
        int b2 = 0;
        if(i + 1 < n){
            b1 = s[1 + i];
        }
        if(i + 2 < n){
            b2 =s[2 + i];
        }
        int val  = (b0 << 16) | (b1 << 8) | b2;
        int c0 = (val >> 18) & 63;
        int c1 = (val >> 12) & 63;
        int c2 = (val >> 6) & 63;
        int c3 = (val) & 63;
        ans += table[c0];
        ans += table[c1];

        if (i + 1 < n) {
            ans += table[c2];
        } else {
            ans += '=';
        }
        if (i + 2 < n) {
            ans += table[c3];
        } else {
            ans += '=';
        }
    }
    cout << ans << endl;
    return 0;
}