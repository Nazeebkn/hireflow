export const createNotificationReadTracker = () => {
  const completedIds = new Set();
  const pendingIds = new Set();

  return {
    begin(id) {
      const key = String(id);
      if (completedIds.has(key) || pendingIds.has(key)) {
        return false;
      }
      pendingIds.add(key);
      return true;
    },
    complete(id) {
      const key = String(id);
      pendingIds.delete(key);
      if (completedIds.has(key)) {
        return false;
      }
      completedIds.add(key);
      return true;
    },
    fail(id) {
      pendingIds.delete(String(id));
    },
    markMany(ids) {
      let newlyReadCount = 0;
      ids.forEach((id) => {
        const key = String(id);
        pendingIds.delete(key);
        if (!completedIds.has(key)) {
          completedIds.add(key);
          newlyReadCount += 1;
        }
      });
      return newlyReadCount;
    },
  };
};
