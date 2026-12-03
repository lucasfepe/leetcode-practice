"""
Problem: custom - Keep at most two

Given an integer array nums sorted in non-decreasing order, remove extra
copies in place so each value appears at most twice, keeping the original
order. Return k, the number of elements kept. The first k elements of nums
must hold the result.

Examples:
    [1,1,1,2,2,3]         -> k=5, nums[:5] = [1,1,2,2,3]
    [0,0,1,1,1,1,2,3,3]   -> k=7, nums[:7] = [0,0,1,1,2,3,3]
    [7]                   -> k=1, nums[:1] = [7]

Plain-English plan:


Time:
Space:
"""


class Solution(object):
    def removeDuplicates(self, nums):
        # Write one line of code under each step. Questions are prompts, not answers.

        # Step 1: Edge case
        #   What should happen if nums is very short? How short is
        #   "too short to have a third copy of anything"?
        if len(nums) < 3: return len(nums)
        # Step 2: Set up your variable(s)
        #   You'll need something that remembers "where the next kept
        #   element should go". What should it start at, and why?
        write = read = 2
        # Step 3: Loop over the array
        #   Which index should the loop start from? Does it have to be 0?
        while read < len(nums):
            # Step 4: Decide whether to keep the current element
            #   The array is sorted. To know if this would be a THIRD copy,
            #   which ONE earlier value do you need to compare it with?
            #   (Hint: look at what you've already kept, not the original.)
            if nums[read] != nums[write - 2]:
                # Step 5: If you keep it
                #   Where do you write it, and what do you update afterwards?
                nums[write] = nums[read]
                write += 1
            read += 1
        # Step 6: Return
        #   What does your variable from Step 2 represent by now?

        return write


if __name__ == "__main__":
    s = Solution()

    nums = [1, 1, 1, 2, 2, 3]
    k = s.removeDuplicates(nums)
    assert k == 5, k
    assert nums[:k] == [1, 1, 2, 2, 3], nums[:k]

    nums = [0, 0, 1, 1, 1, 1, 2, 3, 3]
    k = s.removeDuplicates(nums)
    assert k == 7, k
    assert nums[:k] == [0, 0, 1, 1, 2, 3, 3], nums[:k]

    nums = [7]
    k = s.removeDuplicates(nums)
    assert k == 1, k
    assert nums[:k] == [7], nums[:k]

    print("All tests passed")
