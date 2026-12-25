# FM Solutions 1.1.0 ko shop ke Wi-Fi par chalana

Teeno laptops par ek hi **FM Solutions Setup.exe** chalayein. Shop ke trusted Wi-Fi se sab ko connect karein. Main laptop par Windows mein is Wi-Fi ka network profile **Private** hona chahiye. Guest Wi-Fi par laptops ek doosre se connect nahi ho paate agar router ne device isolation lagayi ho.

## Laptop 1 par Main Server

1. Jis laptop par business ka asal data hai, us par pehle **Setup → Backup & restore → Download backup** se ek copy rakh lein. Naye business mein is step ki zaroorat nahi.
2. Installer mein **Main Server** select karein. Agar purana data rakhna hai to **Keep the current business and update FM Solutions** chunein. **Start fresh for a new client** se naya khaali business khulta hai. Bilkul naye laptop par khaali database khud banega.
3. Naye business ke liye internet par portal URL aur activation code enter karein. Owner ka password banayein. **Setup → Business profile** mein business ka naam set karein.
4. **Setup → Users & permissions** mein staff ke liye alag logins banayein. Owner ka password staff ko dene ki zaroorat nahi hai.
5. Owner se login karke **Setup → Connect computers → Create pairing code** dabayein. Screen par server ka naam, IP address aur code aayega.

## Laptop 2 aur 3 par Client Computer

1. Installer mein **Client Computer** chunein. App khol kar apna Main Server select karein. Agar list khaali hai to main laptop par dikhaya gaya Wi-Fi ka IPv4 address likhein.
2. Pairing code enter karein aur **Connect to Main Server** dabayein. Staff ka username aur password daal kar login karein.
3. Teesre laptop ke liye Main Server par **Get code for another laptop** dabayein. Har code sirf ek baar aur 5 minute tak chalta hai. Naya code banate hi pichla code expire ho jata hai.
4. Main Server par business ka naam save karke dono laptops par check karein. Saved entries aam tor par chand seconds mein refresh hoti hain. Alag laptops ki purani databases khud merge nahi hoti hain.

## Rozana istemal aur backup

- Main laptop par app band kar sakte hain. Laptop on, awake aur shop ke Wi-Fi par hona chahiye. Main laptop bahar le ja kar bhi us par kaam kar sakte hain. Doosre laptops ka kaam ruk jayega aur Wi-Fi par wapas aane par woh dobara connect ho jayenge.
- Connection tootne par app khuli rakhein. Login ka waqt khatam hone par unsaved entry ja sakti hai. Agar Save ke waqt connection toot gaya ho to dobara entry karne se pehle **Saved records** check karein.
- Login ke baad connected app band karne par Main Server par backup banta hai. Aakhri 30 automatic copies rehti hain. Main Server ke **Setup → Backup & restore** mein folder aur latest file dekhein. Ek copy kisi alag drive par bhi rakhein. Restore Main Server par karein jab doosre laptops ka kaam band ho.
- Update ke liye sab ka kaam save karke apps band karein. Pehle Main Server par **Keep the current business and update FM Solutions** aur phir baqi laptops par **Client Computer** chunein.
- Sirf ek laptop par kaam ke liye **Standalone Computer** chunein.
