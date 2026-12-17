// Secrets go in the device keystore; everything else in plain app storage.
// SecureStore warns above 2 KB per value, and a saved guide is far bigger than that.
import * as SecureStore from 'expo-secure-store';
import AsyncStorage from '@react-native-async-storage/async-storage';

export const secret = {
  get: (k) => SecureStore.getItemAsync(k).catch(() => null),
  set: (k, v) => SecureStore.setItemAsync(k, v).catch(() => {}),
};

export const store = {
  async get(k, fallback) {
    try {
      const v = await AsyncStorage.getItem(k);
      return v == null ? fallback : JSON.parse(v);
    } catch {
      return fallback;
    }
  },
  set: (k, v) => AsyncStorage.setItem(k, JSON.stringify(v)).catch(() => {}),
};
