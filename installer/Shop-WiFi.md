# FM Solutions 1.2.1 ko shop ke Wi-Fi par chalana

Teeno laptops par ek hi **FM Solutions Setup.exe** chalayein. Sab ko shop ke trusted Wi-Fi se connect karein. Har laptop par Windows mein shop ke Wi-Fi ka network profile **Private** rakhein. Public Wi-Fi ko Private na banayein.

## Agar FM Solutions pehle se chal raha hai

1. Sab laptops par entries save karein. Main Server par **Setup → Backup & restore → Download backup** se ek copy rakh lein. Phir sab apps band karein.
2. Pehle Main Server par nayi EXE chalayein. **Main Server** aur **Keep the current business and update FM Solutions** chunein. **Start fresh** se naya khaali business banega.
3. Agar activation maange toh Main Server par provider ka portal URL check karein aur naya code daalein.
4. Dono clients par bhi nayi EXE chalayein. **Client Computer** chunein. Pehle wale Windows account se app kholein. Usi business ke liye purani pairing kaam karegi.

Developer portal par poore business ka ek software status aata hai. Kisi bhi laptop par FM khula ho toh **Running** dikhega. Aakhri window band hone ki khabar milne par **Closed** aayega. Iske liye sab laptops ko update karein.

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

## Agar router restart ho ya IP badal jaye

1. Client par app khuli rakhein. Pehle se saved IP kaam na kare toh app mDNS aur UDP dono se Main Server dhoondhegi. Purane server ki pehchan match hone par naya IP khud save ho jayega.
2. Agar **Main Server disconnected** dikhe, check karein ke main laptop awake hai aur teeno laptops shop ke Wi-Fi par hain. **Try again** dabayein. App khud bhi dobara koshish karti rahegi.
3. Agar automatic search kaam na kare toh Main Server par owner **Setup → Connect computers → Refresh IP** dabaye. Client par **Enter new IP** chunein, Wi-Fi ka IPv4 address likhein aur **Reconnect** dabayein. Pehle se paired server ke liye naya code nahi chahiye.
4. Agar pehchan match na ho toh IP check karein. Sirf naya server ya business chunne ke liye **Change server** dabayein. **Pair again** aaye toh owner se naya pairing code lein. Dobara pairing par unsaved kaam chala jayega.
5. Guest Wi-Fi ya router mein **AP Isolation / Client Isolation** laptops ko ek doosre se baat karne se rok sakta hai. Aisi surat mein sirf IP likhne se bhi connection nahi banega. Shop ka aisa trusted network istemal karein jahan ye laptops aapas mein connect ho sakte hon.

## Rozana istemal aur backup

- Main laptop par app band kar sakte hain. Laptop on, awake aur shop ke Wi-Fi par hona chahiye. Main laptop bahar le ja kar bhi us par kaam kar sakte hain. Doosre laptops ka kaam ruk jayega aur Wi-Fi par wapas aane par woh dobara connect ho jayenge.
- Connection tootne par app khuli rakhein. Login ka waqt khatam hone par unsaved entry ja sakti hai. Agar Save ke waqt connection toot gaya ho to dobara entry karne se pehle **Saved records** check karein.
- Login ke baad connected app band karne par Main Server par backup banta hai. Aakhri 30 automatic copies rehti hain. Main Server ke **Setup → Backup & restore** mein folder aur latest file dekhein. Ek copy kisi alag drive par bhi rakhein. Restore Main Server par karein jab doosre laptops ka kaam band ho.
- Sirf ek laptop par kaam ke liye **Standalone Computer** chunein.
